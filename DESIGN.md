## User Story

I was on a rec league team with my friends and we tried to practice together to develop our chemistry, tactical understanding and on-court decision-making. However, none of us had coaching experience so we don't know how to run the practice. In order to prepare for it, it took me a lot of time researching. Thus, as a hooper, I want to build an assistant coach agent to help us organize what we should do for each session so that we spend less tine preparing as everyone has a day job or school.

Also, me and my friends play in a fantasy basketball league. As a fantasy manager, I want to take advantage of Agentic AI to find best players available during draft and in the middle of season.

## Design

How the agent works.

The agent digests the problem raised by the user from their hooping experience in plain English, for example, they lose a lot of points during transition. The agent will identify problems into category, then find corresponding drills. Before sending the planner back to the user, the agent will check if all the drills meet the condition filled by the user, like # of available players, time, court. If no drill match the goal and the condition, the agent will search online via Tavily. Game Planner will make suggestions on matchup, subs, starting fives based on user's own understanding of both team. Fantasy Waiver will give ranks for players available in the waiver.

How does it connect (READ/WRITE) to its data and environment?

It reads practice condition, local drills database, ESPN data and online resources if necessary, also, the users' input such as scoring metrics, practice goal, players list.
It writes the checked practice plan by users into browser. It also returns the waiver recommendations along with the supporting evidence.

If there are multiple agents, how do they interact?

For the Practice Planner, the first agent understands the practice goal of the user, then the second agent will select drills and construct practice plan. 
For the Fantasy Waiver, one agent will calculate the ranking and provide evidence for the suggestion, like role improvement in the team, etc. The other agent will check the explanation. 

## Evaluation

For our evaluation, how we design our test cases is that if there are too few players for a drill, limited court space, or a request to retrieve a saved practice, how we identify if the agent passed the evaluation is as follows. First, it excludes all the drills that don't meet any condition provided by the user, for example, the number of players, the court space, or the practice duration. Second, the agent is able to retrieve the previous practice plan if requested by the user across conversations. Third, it can retrieve the practice plan with the same drills, the same order, and the same time length if the condition for the current practice is the same as last time. The last part is to ask for approval if any drills need to be replaced because of a mismatch between the condition and the practice plan. For the result, all 10 offline evaluation passed.

## Token Cost

We used a sample task for our practice planner for cost estimation, which is 8 players, half court, 25 minutes for transition defense practice. The agent made 2 requests. For the target recognition, it made 1,045 inputs and 356 outputs. For the practice planner, it used 405 inputs and 797 outputs. For this example, it cost $0.01255 per task. Tavily search is not involved in this example. The Cloud Run cost remains unknown.

## Metrics

We will track four main metrics. The first one is the save rate for our practice plan. The second one is the cross-conversation retrieval success rate. The third one is response time per task. The last one is the Fantasy explanation review pass rate.

## Risks

The first part is that if the user requests to retrieve the last practice plan, the system will search for it first, then verify the current condition with the user. If there's no fit between the current condition and the previous practice plan, then it will ask the user to approve the replacement. For the Fantasy agent, when the sample size for a player's waiver selection is not sufficient, the agent will not make the comparison. Only if there are at least 3 games for a player with and without the injured teammate, the agent will show the comparison and include this player in the waiver selection.

