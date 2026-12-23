# Council in Oracle Java desktop

Open **Council** in Oracle’s desktop window. Type a question, choose **Review**, leave the length on **Short**, then click **Run Council** or press **Ctrl + Enter**. For a quick first try, ask “What are three ways to compare two used laptops before buying one?”

One local model is enough. For example, Gemma can write a draft, examine it from a skeptical perspective and use the critique to revise its answer. A seat is a role assigned to a model. When seats share a model they can share the same blind spots. Even a unanimous result can be wrong.

## Reading a run

- **Discussion** shows each contribution as it arrives, with its role, model and current state. The first model may need time to load. The progress bar counts finished turns against the maximum for this run. Some styles finish early.
- **Answer** opens when the run finishes. Use **Copy** here for the final answer alone. Use **Copy** in Discussion for the question and contributions.
- **Stop** requests cancellation of the active model call and prevents later turns. Completed contributions remain available. Closing just the Council window leaves a run going. Reopen it to check progress.
- **Clear run** removes the current result from the server. The editable question stays in the open window. Running again replaces the previous session. Copy anything you want to keep before starting another run or quitting Oracle.

## Choosing a style

| Style | What happens |
| --- | --- |
| Merge | Each seat responds independently. The chair combines the strongest supported ideas. |
| Review | The first seat drafts, the others critique, and the first seat revises. A single seat can critique its own draft. |
| Debate | Seats start independently. In each of one to three rounds, everyone reads the same previous round before revising. The chair synthesizes the last round. |
| Route | The chair picks the most suitable seat. That seat answers. An invalid choice falls back to the first seat and displays a notice. |
| Triumvirate | A reviewer lists checks, a builder proposes an answer, and the reviewer requests corrections. Once a draft passes, an optimizer can improve it. The reviewer checks the changes. Unapproved optimizations are discarded. The builder delivers the answer and any open issues. |
| Magi | The chair proposes an answer. Three judges assess evidence, safety and practical fit. Approval requires two votes, or all three if any judge flags critical stakes. An unclear vote counts as a critical objection. You can allow one amendment and second vote. A failed final vote produces a rejection summary. |

Merge, Review, Debate and Route allow one to eight seats. **+ Seat** adds one and **Remove** removes the last. Choose the perspective and the model on each row. Choose **Refresh** after changing the local model list. Triumvirate and Magi have three fixed roles. In Triumvirate the desktop’s round selector limits each review stage separately.

## What stays local

Council runs one turn at a time through Oracle’s local model engine. Choosing different models can add loading time. The last model used stays selected in the running engine. Council and normal chat take turns using that engine.

Council uses the question you enter, selected models’ system instructions, and relevant contributions from this run. It does not fetch chat history, project files, memory or web results. It cannot execute code, perform tests or authorize actions. Votes and reviews are generated opinions. Do not enter private credentials.

The server holds one session in memory and does not add it to chat history. Other local programs with access to Oracle’s loopback API can read or control that session. Clearing or replacing it cannot remove copies you saved elsewhere, including the system clipboard.

Short, Normal and Long allow up to 320, 768 and 1,536 tokens per contribution. A synthesized answer can use twice that allowance. Actual limits depend on available context. The complete question is retained. A **Shortened notes** label means earlier contributions were excerpted to fit that model. A **truncated** label means a response hit a limit. If context is insufficient, shorten the question or increase model context in Oracle settings.

## Local API

Use the same loopback address and port as Oracle. Send UTF-8 JSON with the application/json content type. A minimal request to POST /api/council uses the currently selected local model.

~~~json
{"question":"What should I check before buying a used laptop?","style":"review","length":"short"}
~~~

| Request | Result |
| --- | --- |
| POST /api/council | Starts a run and returns HTTP 202 with an id. A second concurrent run returns 409. |
| GET /api/council | Returns idle or the current session. |
| GET /api/council/{id} | Returns progress for that session or 404 after it has been cleared or replaced. |
| POST /api/council/{id}/cancel | Send an empty JSON object to cancel. |
| POST /api/council/{id}/clear | Send an empty JSON object after the run ends to discard it. |

Poll about once per second while status is running or cancelling. Terminal states are completed, failed and cancelled. The response includes turns, answer, notice and message. A rejected Magi proposal is a completed vote. Read its answer for the outcome.

The question accepts 1–12,000 characters subject to the chosen models’ context limits. Optional style values are merge (default), review, debate, route, triumvirate and magi. Optional length values are short (default), normal and long. For flexible styles, each item in seats can specify a role of analyst, creative, skeptic, expert or teacher and a model id from GET /api/models. Fixed styles accept exactly three model entries in role order. Set chair to another listed model id when the style has a chair. Omitted model ids use the current local model.

Debate accepts rounds. Triumvirate accepts fixRounds and deltaRounds. Each accepts 1–3 and defaults to 1. Magi accepts the boolean amend, which defaults to true. Model selection is limited to Oracle’s configured catalog. Model output cannot specify a new server or invoke tools.
