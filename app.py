"""AI Assistant Coach web app; /chat retains Project 1's response/session_id/tool_calls contract."""
import asyncio
from dataclasses import dataclass, field
import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import time
from pathlib import Path
from uuid import uuid4
from dotenv import load_dotenv
from litellm import RateLimitError
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from starlette.concurrency import run_in_threadpool
from pydantic import BaseModel, ConfigDict, Field

HERE=Path(__file__).parent
load_dotenv(HERE/'.env')
import store
from context_panel import AgentContexts, PanelHooks, add_context_panel
from research import RunState, classify_practice_goal, compare_player_style, deep_research, explain_waiver, extract_web_drills, profile_opponent, propose_practice
from gameplan import GameRequest, build_game_plan, parse_roster
from player_analysis import PlayerRequest, analyze_players
from nba_fantasy.espn import ToolError
from waiver import WaiverRequest, analyze_waivers
from practice import (
    APPROVE_REPLACEMENTS, CANCEL_REPEAT, CONFIRM_SAVED_RESOURCES, GOAL_LABELS, RESOURCE_LABELS,
    PracticeLimits, PracticePrompt, PracticeRequest, SavedSchedule, Schedule, approved_replacements,
    check, public_drill_query, publish, requested_schedule, resources_in, reuse_requested,
    web_review_candidates, web_schedule,
)
from web_sources import search as search_web, search_available

app=FastAPI(title='AI Assistant Coach')
sessions={}
chats={}
add_context_panel(app,sessions)
capacity=asyncio.Semaphore(3)
TIMEOUT=240
MAX_SESSIONS=100
REPLACEMENT_KEY = secrets.token_bytes(32)
WELCOME_REQUEST = re.compile(
    r"(?:hi|hello|hey)(?: (?:there|coach))?|good (?:morning|afternoon|evening)"
    r"|what can you (?:do|help (?:me )?with)|how can you help(?: me)?",
    re.IGNORECASE,
)
WELCOME = (
    "Hey! I can help with both your basketball team and your fantasy league.\n\n"
    "- **Tactics chat** helps you break down a play, solve a matchup problem, or study how a team plays.\n"
    "- **Game planner** suggests starters, substitutions, and matchup adjustments for your roster.\n"
    "- **Practice planner** builds drills around your goal, attendance, court space, and time.\n"
    "- **Practice memory** lets you save a checked plan and repeat it in a new chat.\n"
    "- **NBA player analysis** helps you study a player's style or compare fantasy value under your league's scoring.\n"
    "- **Fantasy waiver selection** ranks your shortlist and explains the top pickup. "
    "Open it from NBA player analysis.\n\n"
    "What would you like to work on?"
)

class PracticeMemory(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    team_notes: str = Field(default='', max_length=1500)
    previous_plan: str = Field(default='', max_length=4500)
    saved_schedule: SavedSchedule | None = None


class ChatInput(BaseModel):
    model_config=ConfigDict(extra='forbid')
    message:str=Field(min_length=1,max_length=8000)
    session_id:str|None=Field(default=None,min_length=1,max_length=100)
    practice_memory: PracticeMemory | None = None

@dataclass
class RepeatState:
    saved: SavedSchedule
    resources: dict = field(default_factory=dict)
    ticket: str | None = None


def repeat_plan(saved: SavedSchedule, limits: PracticeLimits, approval: str | None = None) -> dict:
    resource_data = {key: getattr(limits, key) for key in RESOURCE_LABELS}
    request = PracticeRequest(goal=saved.goal, **resource_data)
    original = Schedule(blocks=saved.blocks)
    conflicts = check(original, request)
    proposal = original
    source = "saved"
    if conflicts:
        signed_fields = json.dumps([saved.goal, [b.model_dump() for b in original.blocks], resource_data], sort_keys=True)
        ticket = hmac.new(REPLACEMENT_KEY, signed_fields.encode(), hashlib.sha256).hexdigest()
        if not approval or not hmac.compare_digest(ticket, approval):
            return {
                "status": "needs_replacement_approval", "focus": GOAL_LABELS[saved.goal],
                "rejected_conflicts": conflicts, "approval_token": ticket, "blocks": [],
                "message": "The saved plan needs changes. Approve replacements to continue, or change today's resources.",
            }
        proposal = approved_replacements(original, request)
        source = "revised_saved"
        unresolved = check(proposal, request)
        if unresolved:
            return {
                "status": "blocked", "focus": GOAL_LABELS[saved.goal], "blocks": [],
                "rejected_conflicts": conflicts, "unresolved_conflicts": unresolved,
                "message": "A fitting replacement could not be found in the drill catalog.",
            }
    return {**publish(request, proposal), "focus": GOAL_LABELS[saved.goal],
            "source": source, "rejected_conflicts": conflicts, "resources": resource_data}


def chat_repeat(data: ChatInput, chat: dict) -> tuple[str, dict] | None:
    text = data.message.strip()
    normalized = text.casefold().rstrip(".!?")
    resources = resources_in(text)
    confirm = normalized in CONFIRM_SAVED_RESOURCES
    approve = normalized in APPROVE_REPLACEMENTS
    cancel = normalized in CANCEL_REPEAT
    repeat = reuse_requested(text)
    pending: RepeatState | None = chat.get("repeat")
    if repeat:
        saved = data.practice_memory.saved_schedule if data.practice_memory else None
        if not saved:
            chat.pop("repeat", None)
            return ("I couldn't find a saved Practice planner schedule I can repeat exactly. "
                    "Save a checked catalog plan to Practice memory first.", {"status": "no_saved_plan"})
        pending = chat["repeat"] = RepeatState(requested_schedule(saved, text))
    elif pending is None:
        return None
    elif cancel:
        chat.pop("repeat", None)
        return "Okay. Your saved plan is still in Practice memory.", {"status": "repeat_cancelled"}
    elif not (resources or confirm or approve):
        chat.pop("repeat", None)
        return None

    # New resource values invalidate earlier approval, even in the same chat.
    if resources:
        if any(pending.resources.get(key) != val for key, val in resources.items()):
            pending.ticket = None
        pending.resources.update(resources)
    if confirm:
        for key in RESOURCE_LABELS:
            pending.resources.setdefault(key, getattr(pending.saved, key))
    missing = [key for key in RESOURCE_LABELS if key not in pending.resources]
    if missing:
        defaults = pending.saved
        court = f"{defaults.court} court"
        question = ", ".join(RESOURCE_LABELS[key] for key in missing)
        result = {"status": "confirm_resources", "missing_resources": missing}
        return (f"The saved plan used {defaults.players} players, {court}, and {defaults.minutes} minutes. "
                f"For today, please confirm the {question}. "
                "You can say ‘same as last time’ to use the saved values for the missing details.", result)

    result = repeat_plan(pending.saved, PracticeLimits(**pending.resources), pending.ticket if approve else None)
    if result["status"] == "needs_replacement_approval":
        pending.ticket = result.pop("approval_token")
        description = "\n".join(f"- {conflict}" for conflict in result["rejected_conflicts"])
        return f"The saved plan does not fit today's conditions.\n\n{description}\n\nReply **Approve replacements** to adjust only what is needed.", result
    chat.pop("repeat", None)
    if result["status"] == "checked":
        lead = ("I reused the saved drills, order, and time." if result["source"] == "saved"
                else "Here is the checked plan after the approved changes.")
        return lead, result
    return result["message"], result


def reply(text,session_id=None,traces=None,**extra):
    return {'response':text,'session_id':session_id,'tool_calls':traces or [],**extra}

@app.exception_handler(Exception)
async def unexpected(request,exc):
    logging.exception('Request failed',exc_info=exc)
    return JSONResponse(reply('The request could not finish. Please retry.'),status_code=500)

from fastapi.exceptions import RequestValidationError
@app.exception_handler(RequestValidationError)
async def invalid_input(request,exc):
    return JSONResponse(reply('Send a JSON object with a nonempty message of at most 8,000 characters and optional session_id and practice_memory.'),status_code=400)

@app.get('/')
def index(): return FileResponse(HERE/'index.html',headers={'Cache-Control':'no-cache'})
@app.get('/app.js')
def script(): return FileResponse(HERE/'app.js',media_type='application/javascript',headers={'Cache-Control':'no-cache'})
@app.get('/style.css')
def style(): return FileResponse(HERE/'style.css',media_type='text/css',headers={'Cache-Control':'no-cache'})
@app.get('/health')
def health(): return {'ok':store.DB.exists(),'service':'courtlab','database_ready':store.DB.exists()}
@app.get('/catalog')
def catalog(): return {**store.catalog(),'web_search_available':search_available()}
@app.get('/manifest')
def manifest(): return json.loads((HERE/'data/manifest.json').read_text())
@app.get('/evidence/{source_id}')
def evidence(source_id:str):
    item=store.evidence(source_id)
    return JSONResponse(item,status_code=404 if 'error' in item else 200)
@app.get('/sessions/{session_id}')
def history(session_id:str):
    chat=chats.get(session_id)
    if not chat: return JSONResponse(reply('Session expired; start a new chat.'),status_code=404)
    return {'session_id':session_id,'messages':chat['history']}
@app.delete('/sessions/{session_id}')
def delete_session(session_id:str):
    chat=chats.get(session_id)
    if chat and chat['lock'].locked():
        return JSONResponse(reply('Research is still running.',session_id),status_code=409)
    chats.pop(session_id,None); sessions.pop(session_id,None)
    return {'ok':True,'session_id':session_id}

def resolve(data):
    if not data.message.strip(): return None,JSONResponse(reply('Enter a research question.'),status_code=400)
    now=time.time()
    for sid in list(chats):
        if now-chats[sid]['updated']>3600 and not chats[sid]['lock'].locked():
            chats.pop(sid);sessions.pop(sid,None)
    if data.session_id:
        if data.session_id not in chats:
            return None,JSONResponse(reply('Session expired; start a new chat.'),status_code=404)
        sid=data.session_id
    else:
        if len(chats)>=MAX_SESSIONS:
            return None,JSONResponse(reply('Server session capacity reached; try again later.'),status_code=503)
        sid=str(uuid4())
        chats[sid]={'history':[],'lock':asyncio.Lock(),'updated':now}
    if chats[sid]['lock'].locked():
        return None,JSONResponse(reply('A question is already running in this chat.',sid),status_code=409)
    if len(chats[sid]['history'])>=40:
        return None,JSONResponse(reply('This chat reached its turn limit. Start a new chat.',sid),status_code=409)
    return sid,None

async def perform(data,sid,emit):
    chat=chats[sid]
    async with chat['lock']:
        message = data.message.strip()
        show_welcome = WELCOME_REQUEST.fullmatch(message.rstrip("!?.").strip())
        repeat = None if show_welcome else chat_repeat(data, chat)
        if show_welcome or repeat is not None:
            if show_welcome:
                answer, meta = WELCOME, {'status': 'welcome'}
            else:
                answer, plan = repeat
                meta = {'status': 'practice', 'practice': plan}
            chat['history'] += [{'role': 'user', 'content': message},
                                {'role': 'assistant', 'content': answer, 'tool_calls': [], 'research': meta}]
            chat['updated'] = time.time()
            return reply(answer, sid, research=meta), 200
        # Each run receives bounded chat history and any explicitly saved practice memory.
        sessions[sid]=AgentContexts()
        hooks=PanelHooks(sessions[sid],emit)
        state=RunState(hooks,deadline=time.monotonic()+TIMEOUT)
        context={'latest_question':data.message.strip(),'prior_conversation':[
            {'role':m['role'],'content':m['content']} for m in chat['history'][-8:]]}
        if data.practice_memory:
            memory = {key: value for key, value in data.practice_memory.model_dump(exclude={'saved_schedule'}).items() if value}
            if memory:
                context['saved_practice_memory'] = memory
        try:
            async with asyncio.timeout(TIMEOUT):
                async with capacity:
                    answer,meta=await deep_research(json.dumps(context,ensure_ascii=False),state)
            result=reply(answer,sid,state.traces,research=meta)
            chat['history'] += [{'role':'user','content':data.message.strip()},
                {'role':'assistant','content':answer,'tool_calls':state.traces,'research':meta}]
            code=200
        except RateLimitError:
            result=reply('The research model is temporarily busy. Please wait a moment and retry. Your earlier conversation is preserved.',sid,state.traces,research={'status':'rate_limited'})
            code=429
        except TimeoutError:
            result=reply('Research reached its four-minute limit. Narrow the question and retry. Partial tool results are preserved below.',sid,state.traces,research={'status':'timeout'})
            code=504
        except Exception:
            logging.exception('Research run failed')
            result=reply('Research could not finish. Check model access, Google Cloud credentials and quota, then retry.',sid,state.traces,research={'status':'error'})
            code=502
        chat['updated']=time.time()
        return result,code

async def try_web_practice(limits: PracticeLimits, topic: str) -> tuple[dict | None, str]:
    if not search_available():
        return None, "Web search is unavailable here. No online drills were checked."
    query = public_drill_query(topic)
    if not query:
        return None, "Try describing the basketball drill or game situation more specifically."
    try:
        async with asyncio.timeout(26):
            results = await search_web(query, analysis=True)
            if results.get("error"):
                return None, "Web search did not complete. Please try again."
            sources = {entry["source_id"]: entry for entry in results.get("passages", [])}
            if sources:
                suggestions = await extract_web_drills(limits, topic, sources)
                rows = web_schedule(limits, suggestions, sources)
                if rows:
                    return {
                        "focus": topic.capitalize(), "status": "checked", "source": "web",
                        "blocks": rows, "used_minutes": sum(row["minutes"] for row in rows),
                        "rejected_conflicts": [], "unresolved_conflicts": [],
                    }, ""
                candidates = web_review_candidates(limits, suggestions, sources)
                if candidates:
                    return {
                        "status": "review", "focus": topic.capitalize(), "source": "web",
                        "review_candidates": candidates,
                    }, ""
    except Exception as exc:
        logging.info("Practice web fallback unavailable (%s).", type(exc).__name__)
        return None, "Online drill checking did not complete. Please try again."
    return None, "No online drill had a documented setup that fit your players, court and time."


@app.post('/player-analysis')
async def player_analysis(data: PlayerRequest):
    try:
        result = await run_in_threadpool(analyze_players, data)
    except ToolError as exc:
        error = exc.result
        return JSONResponse(error, status_code=502 if error["retryable"] else 422)
    if data.my_style:
        try:
            async with asyncio.timeout(15):
                result["style_lesson"] = await compare_player_style(data.my_style, result)
        except Exception as exc:
            logging.info("Player style analysis unavailable (%s).", type(exc).__name__)
        if not result.get("style_lesson"):
            result["style_notice"] = "Personalized style coaching is unavailable right now. You can still review the player stats."
    return result


@app.post('/waiver-selection')
async def waiver_selection(data: WaiverRequest):
    try:
        result = await run_in_threadpool(analyze_waivers, data)
    except ToolError as exc:
        return JSONResponse(exc.result, status_code=502 if exc.result["retryable"] else 422)
    if result["recommended"]:
        try:
            async with asyncio.timeout(15):
                explanation = await explain_waiver(result)
        except Exception as exc:
            logging.info("Waiver explanation unavailable (%s).", type(exc).__name__)
            explanation = None
        result["agent_explanation"] = explanation
    return result


@app.post('/game-plan')
async def game_plan(data: GameRequest):
    try:
        players = parse_roster(data.roster, data.on_court)
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    signals = []
    try:
        async with asyncio.timeout(12):
            signals = (await profile_opponent(data.opponent)).signals
    except Exception as exc:
        logging.info("Opponent profiling unavailable (%s); using general tactics.", type(exc).__name__)
    return build_game_plan(data, players, signals)


@app.post('/practice-plan')
async def practice_plan(data: PracticePrompt | PracticeRequest):
    description = ""
    topic = ""
    if isinstance(data, PracticePrompt):
        description = data.description
        if reuse_requested(description):
            if not data.saved_schedule:
                return {"status": "no_saved_plan", "message": "Save a checked catalog plan to Practice memory first."}
            return repeat_plan(requested_schedule(data.saved_schedule, description), data, data.replacement_approval)
        try:
            async with asyncio.timeout(20):
                match = await classify_practice_goal(data)
        except Exception as exc:
            logging.info("Practice goal classification unavailable (%s).", type(exc).__name__)
            return JSONResponse(
                {"error": "Could not identify a practice focus right now. Please try again."},
                status_code=503,
            )
        topic = match.search_terms
        if match.status == "unsupported":
            result, web_notice = await try_web_practice(data, topic)
            if result:
                return result
            return {
                "status": "unsupported",
                "message": match.message or "The local drill library does not cover this situation.",
                "web_notice": web_notice,
            }
        if match.status != "matched" or match.goal is None:
            return {"status": "clarify", "message": match.message or "Which specific situation would you like to practice?"}
        data = PracticeRequest(goal=match.goal, **data.model_dump(exclude={"description", "saved_schedule", "replacement_approval"}))

    proposal = None
    try:
        async with asyncio.timeout(20):
            if description:
                proposal = await propose_practice(data, description=description)
            else:
                proposal = await propose_practice(data)
    except Exception as exc:
        logging.info("Practice planner unavailable (%s); using catalog.", type(exc).__name__)
    result = {"focus": GOAL_LABELS[data.goal], **publish(data, proposal)}
    if result["status"] == "checked":
        return result
    web_result, web_notice = await try_web_practice(data, topic or GOAL_LABELS[data.goal])
    if web_result:
        web_result["rejected_conflicts"] = result["rejected_conflicts"]
        return web_result
    return {**result, "web_notice": web_notice}


@app.post('/chat')
async def chat(data:ChatInput):
    sid,error=resolve(data)
    if error:return error
    result,code=await perform(data,sid,lambda event:None)
    return JSONResponse(result,status_code=code)

@app.post('/run')
async def run(data:ChatInput,request:Request):
    sid,error=resolve(data)
    if error:return error
    queue=asyncio.Queue()
    async def work():
        result,code=await perform(data,sid,queue.put_nowait)
        queue.put_nowait({'type':'done','status_code':code,**result})
    task=asyncio.create_task(work())
    async def events():
        try:
            yield 'data: '+json.dumps({'type':'start','session_id':sid})+'\n\n'
            while True:
                try: event=await asyncio.wait_for(queue.get(),timeout=10)
                except TimeoutError:
                    yield ': keepalive\n\n'; continue
                yield 'data: '+json.dumps(event,ensure_ascii=False,default=str)+'\n\n'
                if event['type']=='done':break
        finally:
            task.cancel()
            await asyncio.gather(task,return_exceptions=True)
    return StreamingResponse(events(),media_type='text/event-stream',headers={'Cache-Control':'no-cache','X-Accel-Buffering':'no'})

if __name__=='__main__':
    import uvicorn
    uvicorn.run(app,host='0.0.0.0',port=int(os.getenv('PORT','8080')))
