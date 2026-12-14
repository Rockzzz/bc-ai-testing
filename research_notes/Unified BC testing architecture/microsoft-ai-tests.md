# Microsoft Business Central AI testing offerings (December 2026)

Research date: 12 December 2026. Sources are Microsoft Learn pages fetched that day and files read from GitHub `microsoft/BCApps` (`main` and release branches) and the start of `microsoft/BCTech` `LICENSE`. Marketing and blog posts were not used as evidence of an API. No app was installed and no customer tenant was called.

Two distinct source apps exist. They are not the same component, and the docs say the second one is driven by the first.

1. **AI Test Toolkit** (Learn name: **Evaluation**, formerly AI Test Toolkit). App in `microsoft/BCApps`, not in the System Application.
2. **Agent Test Library**, which exposes codeunit **"Library - Agent"**. A separate test-library app that depends on the AI Test Toolkit. Current Learn "Write agent tests" uses this library. It is not a release-plan-only promise: the codeunit is in the repo. It is also not a standalone agent-testing product outside Evaluation.

The legacy URL `https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/developer/ai-test-toolkit` was not fetched. Canonical Learn pages found by search use the `ai-test-copilot-*` paths below.

`microsoft/ALAppExtensions` path `src/Tools` returned HTTP 404. The toolkit source checked is in BCApps. A later GitHub API call for that repo's description hit a rate limit, so archive status was not re-checked.

Adjacent products that are **not** these two apps: Microsoft 365 Copilot Evaluations CLI, Copilot Studio's Copilot Agent Kit, and Copilot Studio's "Test an agent" preview. They were not reviewed beyond enough to keep them separate.

The in-platform **Test Runner** (standard AL test host) is a dependency of the AI Test Toolkit. The full application test libraries are not.

## What are the canonical names, object IDs, and delivery forms?

### Takeaway

Evaluation is the installable app **"AI Test Toolkit"** (`2156302a-872f-4568-be0b-60968696f0d5`), object range 149030–149050, compiled from BCApps `src/Tools/AI Test Toolkit`. Agent tests are an `AIT Test Type` value inside that app, plus a second app **"Agent Test Library"** (`5afe217e-507a-40b4-9aa5-f4325b6e8230`), range 130560–130569, whose public helper is codeunit 130560 **"Library - Agent"**. Neither app was found as an AppSource download in the docs fetched. Both are MIT-licensed source you compile and publish. The toolkit is not platform code in the System Application.

### Cited Findings

- Learn calls the feature **Evaluation for AL (formerly AI Test Toolkit)** and lists "Build and validate Business Central agents in evaluation runs" as one capability of that same feature. — [Evaluation](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/developer/ai-test-copilot-testtool)
- The overview page says the same rename and points at agent evaluation scenarios inside Evaluation. — [Test the Copilot capability in AL](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/developer/ai-test-copilot)
- Related links from those pages go to `https://github.com/microsoft/BCApps/blob/main/src/Tools/AI%20Test%20Toolkit/README.md`. The README title is **BC Copilot Eval Toolkit**. — [README](https://github.com/microsoft/BCApps/blob/main/src/Tools/AI%20Test%20Toolkit/README.md)
- `app.json` on `main` (fetched raw 12 Dec 2026): `"name": "AI Test Toolkit"`, `"publisher": "Microsoft"`, `"id": "2156302a-872f-4568-be0b-60968696f0d5"`, `"version": "30.0.0.0"`, `"platform": "30.0.0.0"`, `"target": "Cloud"`, `"idRanges": [{ "from": 149030, "to": 149050 }]`, brief "Provides tools for AI feature evaluation." Dependencies: System Application `63ca2fa4-4f03-4f2b-a480-172fef340d3f` 30.0.0.0 and Test Runner `23de40a6-dfe8-4f80-80db-d70f83ce8caf` 30.0.0.0. `internalsVisibleTo` includes Agent Test Library `5afe217e-507a-40b4-9aa5-f4325b6e8230`. — [app.json on main](https://github.com/microsoft/BCApps/blob/main/src/Tools/AI%20Test%20Toolkit/app.json)
- Same app id and name on release branches, with lockstep versions: `releases/27.x` version **27.14.0.0**, platform **27.0.0.0**, target Cloud, dependencies System Application and Test Runner only (no `internalsVisibleTo`, and the file contains no "Agent Test" string); `releases/28.5` **28.5.0.0** / platform **28.0.0.0**; `releases/28.x` **28.8.0.0** / platform **28.0.0.0**; `releases/29.x` **29.3.0.0** / platform **29.0.0.0**. 28.x and 29.x app.json files include `internalsVisibleTo` Agent Test Library. All of these set `"target": "Cloud"`.
- Objects read from `main` source (namespace `System.TestTools.AITestToolkit` unless noted):
  - permissionset **149030** `"AI Test Toolkit"`, `Caption = 'AI Eval Toolkit'`, `Assignable = true`, includes `"AI Test Toolkit - View"` and `TestRunner`
  - permissionset **149033** `"AI Test Toolkit - Read"`, `Access = Internal`
  - permissionset **149034** `"AI Test Toolkit - View"`, `Access = Internal`, `Assignable = false`
  - codeunit **149037** `"AIT AL Test Suite Mgt"` with public `ImportTestInputs` (three overloads) and `ImportAITestSuite`
  - codeunit **149042** `"AIT Test Run Iteration"`, `Access = Internal`
  - codeunit **149044** `"AIT Test Context"`
  - codeunit **149048** `"Agent Test Context"` (also present on `releases/28.x`)
  - page **149030** `"AIT Test Method Lines API"` — `APIPublisher = 'microsoft'`, `APIGroup = 'aiTestToolkit'`, `APIVersion = 'v2.0'`, `EntitySetName = 'aitTestMethodLines'`, `Editable = false`
  - page **149031** `"AIT Test Suite"`, `Caption = 'AI Eval Suite'`
  - page **149038** `"AIT Log Entry API"` — same publisher/group/version, `EntitySetName = 'aitTestLogEntries'`, `EntityName = 'aiTestLogEntry'`, `DelayedInsert = true`; field-level `Editable = false`. Docs: "You can also use the API (page 149038 "AIT Log Entry API") to get the result for a suite."
  - page **149040** `"AIT Test Suite List"`, `Caption = 'AI Eval Suites'`
  - page **149042** `"AIT CommandLine Card"`
  - enum **149041** `"AIT Test Type"`: value 0 `Copilot`, value 1 `Agent` (Agent value also present on `releases/28.x`)
- File `Permissions/AITestToolkitObj.PermissionSet.al` exists; its object id was not opened.
- XML examples in Learn use `TestRunnerId="130451"` and name it **Test Runner - Isol. Disabled**. Example line `CodeunitID="133540"` is inside a sample suite XML, outside the toolkit id range, and is not a toolkit object. — [Evaluation](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/developer/ai-test-copilot-testtool), [Write agent tests](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/developer/ai-test-copilot-agent-tests)
- Agent Test Library `app.json` on `main`: name **"Agent Test Library"**, id `5afe217e-507a-40b4-9aa5-f4325b6e8230`, version **30.0.0.0**, platform **30.0.0.0**, `"target": "OnPrem"`, id range **130560–130569**, brief "Test library for automating agent related tests." Depends on AI Test Toolkit 30.0.0.0 and Library Assert `dd0be2ea-f733-4d65-bb34-a28f4624fb14` 30.0.0.0. `internalsVisibleTo` includes **"Agent Test Internal Library"** `66d1f41b-f670-4788-a2b3-0f82b4e5c05b` (that app was not opened). Path: `src/Tools/Test Framework/Test Libraries/LibraryAgent/`. — [app.json](https://github.com/microsoft/BCApps/blob/main/src/Tools/Test%20Framework/Test%20Libraries/LibraryAgent/app.json)
- Same library app.json exists on `releases/29.0` (version 29.0.0.0, platform 29.0.0.0, target OnPrem) and `releases/29.x` (29.3.0.0 / platform 29.0.0.0 / OnPrem).
- codeunit **130560** `"Library - Agent"`, namespace `System.TestLibraries.Agents`, file `LibraryAgent/src/LibraryAgent.Codeunit.al`. Summary in source: helpers to create tasks, simulate user input, wait for completion, and capture output. Same codeunit id confirmed on `releases/29.0`. The file and `LibraryAgent/app.json` returned HTTP 404 on `releases/28.0`, `releases/28.5`, and `releases/28.x`.
- Learn: an agent test is a standard AL test with `TestType = AITest`. The **AI Test Suite** iterates the dataset. `Library - Agent` runs turns. A sample suite XML sets `TestType="Agent"` and `TestRunnerId="130451"`. — [Write agent tests](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/developer/ai-test-copilot-agent-tests)
- Working sample cited by Learn, not the framework itself: `SalesValidationAgent3P` at `https://github.com/microsoft/BCTech/tree/master/samples/BCAgents/SalesValidationAgent/test`. Directory listing of that path was rate-limited, so file names inside the sample were not confirmed.
- Update **28.2** for **Business Central 2026 release wave 1** says to use the Evaluation framework to test Copilot and agent behavior, linking the Evaluation page. Update **28.1** lists "Envision and design AI agents" as public preview "now on production environments and with evaluation tool." — [Update 28.2](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/whatsnew/whatsnew-update-28-2), [Update 28.1](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/whatsnew/whatsnew-update-28-1)
- A Learn article on test handlers states it applies to **Business Central 2026 release wave 2** and mentions a prerelease of runtime 18 and **Business Central Server version 29**. That is the only version-to-wave mapping fetched for 29. — [Create test codeunits and test methods](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/developer/devenv-test-codeunits-and-test-methods)
- Repo metadata for `microsoft/BCApps` on 12 Dec 2026: default branch `main`, license SPDX **MIT**, `pushed_at` **2026-12-12T06:34:26Z**. Latest commit touching `src/Tools/AI Test Toolkit`: **2026-12-10T09:01:12Z**, `718939045e`, message "[AI Monetization 2.0] Migrate agent quota checks and consumption to AI consumption V2 (#14795)". Latest commit touching that path on `releases/28.x`: **2026-11-10T14:14:35Z**, "App version update 28.8 (#13817)".
- `src/Tools` on BCApps `main` also contains **Performance Toolkit**, **Red Team Scan**, and **Test Framework**. Those were not reviewed and are not treated as part of either project.
- No fetched Learn page says the toolkit is preinstalled, or offers an AppSource / `.app` download URL. The README prerequisite is "The BC Copilot Eval Toolkit is installed."

### Inferences

- Delivery form is source-plus-publish: an AL app under Tools, with its own `app.json`, not a built-in System Application module and not a sample-only snippet. The BCTech sales-validation folder is the sample. The apps are the tooling.
- Docs explicitly place agent tests inside the AI Test Suite / Evaluation. The separate app is the helper library (`Library - Agent`), not a second product name for the same binaries.
- `TestType = AITest` on the test codeunit (Learn) and enum `"AIT Test Type"` values `Copilot` and `Agent` (source) are different layers: the codeunit is an AI test; the suite XML says whether that run is a Copilot eval or an agent eval.
- Page captions in the client are "AI Eval Suites" / "AI Eval Suite" / permission caption "AI Eval Toolkit", while the app and permission set object name remain "AI Test Toolkit".

### Gaps

- Whether a Microsoft-built `.app` is already published into SaaS artifacts or sandboxes was not established. Docs assume the pages exist after the toolkit is installed; they do not say who installs it.
- Object id inside `AITestToolkitObj.PermissionSet.al` was not read.
- Agent Test Internal Library was not opened.
- `releases/28.x` grants `internalsVisibleTo` the Agent Test Library app id, but that library's known path 404s on 28.0, 28.5, and 28.x. A differently pathed copy on the 28 branch was not searched after the known path failed.
- Wave name for platform 27 was not fetched. Platform 28 is titled 2026 release wave 1 on the what's-new pages. Platform 29 is called server version 29 in the 2026 wave 2 test-handler article, which is not a full version matrix.
- BCTech sample tree and ALAppExtensions repo description were not retrieved after GitHub rate limiting.

## What can each project actually do?

### Takeaway

The AI Test Toolkit runs data-driven AL tests of Copilot features: JSONL or YAML datasets, in-AL assertions, or exported output for an external judge. It records logs, tokens, and Copilot credits, and can run the same suite in multiple languages. Agent tests, using that suite plus `Library - Agent`, drive a live Business Central agent through natural-language turns, optional user interventions, and assertions against BC data. They do not drive the web client. They do not, by themselves, score arbitrary tool-call traces.

### Cited Findings

- Evaluation can: test prompt dialogues in AL and VS Code; organize datasets by purpose and prompt variation; set suite metadata (capability, test type, execution frequency); run one suite across languages; verify automatically; track Copilot credits per run, test line, and dataset entry; validate agents in evaluation runs; run fully automated or semi-automated. — [Evaluation](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/developer/ai-test-copilot-testtool)
- In-client flow: **AI Eval Suites** page, import datasets, create a suite, **Start** on the suite or a line. Each test method runs for each dataset line. Results are on **Log Entries**. Output downloads as `.jsonl` or Excel. A dataset can be marked **Sensitive**, which hides input and output. — same page
- AI test datasets are JSONL or YAML. Common elements are `test_setup` and `expected_data`. YAML may set `name`, `description`, and `language`. "While there's no rigid schema required." — [Datasets](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/developer/ai-test-copilot-datasets)
- An AI test calls `AIT Test Context` (`GetInput`, `GetTestSetup`, `GetExpectedData`) and then calls the Copilot AL method under test (example `GenerateTagLine`). Internal checks use AL `Error` / assertions. External checks use `SetTestOutput` and Learn points at tools such as Azure AI Foundry for tone and relevance. — [Write AI tests](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/developer/ai-test-copilot-ai-tests)
- The same write-up shows `Agent Test Context.GetAgentUserSecurityID` when the eval targets an agent. That codeunit is in the AI Test Toolkit (149048), not in the Agent Test Library.
- Agent tests "evaluate the end-to-end behavior of a Business Central agent by sending it natural-language input and then asserting that it took the correct actions in the system." They "verify the full task execution loop" including pause-for-user. They "run against a live agent service and consume Copilot credits." — [Write agent tests](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/developer/ai-test-copilot-agent-tests)
- Documented agent-test mechanics: `Library - Agent.GetAgentUnderTest`, `StopTasks`, `EnsureAgentIsActive`, `RunTurnAndWait`, `FinalizeTurn`; YAML `turns` / `query` (`title`, `from`, `message`, `attachments`) or `query.intervention` (`suggestion` or `instruction`); `expected_data` mostly application-defined; framework-recognized `expected_data.intervention_request.type` values `Assistance`, `ReviewMessage`, `ReviewRecord`, `ResumeTask`, `Retry`, `Approval`, `Permission`; `turn_setup` and suite-level `suite_setup` are handed to test code with no framework schema (a `setup_actions` convention is documented, not enforced); date placeholders `$DateFormula-<formula>$` and `$DateTimeFormula-...$` resolve against `WorkDate`. Legacy `question:` / `GetQuestion()` still accepted; `RunTurnAndWait` does not treat `question:` as input. — [Write agent tests](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/developer/ai-test-copilot-agent-tests), [Datasets](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/developer/ai-test-copilot-datasets)
- Lower-level helpers on `Library - Agent`: `CreateTaskAndWait`, `CreateMessageAndWait`, `ContinueTaskAndWait`, `WaitForTaskToComplete`, `StopAllTasks`, `SetAgentTaskTimeout` (documented default wait **30 minutes**), intervention readers, and `WriteTaskToOutput` / `WriteTurnToOutput`. — [Write agent tests](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/developer/ai-test-copilot-agent-tests)
- `RequiredTestIsolation = Disabled` is required because agent tasks span transactions in another session. — same page
- For agent tests, displayed token usage "reflects only the tokens consumed by the AI evaluators, not the tokens used by the agent runtime during task execution." — [Evaluation](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/developer/ai-test-copilot-testtool)
- README on `main` adds an in-client **AI Eval Command Line Runner** page that exports the latest suite version by repeatedly using **Load Next AI Eval Run Data File**. The package can contain `results.json`, `export-status.json`, per-dataset `evaluation-result-<id>.json`, and `agent-task-details/task-<id>.json`. "A file-writing script is not included." Input, output, messages, and call stacks are read line by line; original line endings are not guaranteed. — [README](https://github.com/microsoft/BCApps/blob/main/src/Tools/AI%20Test%20Toolkit/README.md)
- README also says you can open **AL Test Tool** and run the created eval suite manually.
- Best practices: LLMs change behavior across model updates; rerun suites and keep baselines. Checklist items are automate, realistic prompts, safety and tone, localization, version comparison. No metric names or thresholds are specified. — [Best practices](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/developer/ai-test-copilot-bestpractices)
- Learn says "Run tests as fully automated or semi-automated" but the fetched Evaluation page does not define a semi-automated mode flag. The concrete non-assertion path is `SetTestOutput` plus external review.

### Inferences

- Copilot prompt tests do not require the Agent Test Library. Agent turn-loop tests do, on the branches where that library exists (29.0, 29.x, main).
- "Tool calls" are covered only as whatever the live agent does inside BC, plus optional intervention contracts. There is no documented evaluator that diffs a tool-call transcript against an expected trajectory. Task JSON in the export is troubleshooting output described by the README, not a scoring API.
- UI automation of the BC web client is absent. The toolkit UI is the runner, not the system under test.
- Custom Copilot features are in scope when the test codeunit calls them in AL. There is no documented way to point the toolkit at a prompt with no AL test.

### Gaps

- The exact procedure list on codeunit 149044 and 130560 was not fully enumerated beyond the Learn signatures and the 130560 header comment. Parameter lists for the manual helpers were explicitly deferred by Learn to the codeunit symbols.
- No accuracy-dataset file format beyond the documented JSONL/YAML keys was found (no OpenAI evals JSON, no promptfoo schema).
- "Semi-automated" is unnamed beyond the capability bullet and the external-output path.

## Are they actively maintained, and which BC and AL versions do they support?

### Takeaway

Yes for the toolkit: `main` changed on 10 December 2026 and the repo pushed on 12 December 2026. The toolkit app is versioned with System Application on branches 27, 28, 29, and main (30). `"target": "Cloud"` on every toolkit `app.json` fetched. The Agent Test Library source is on platform 29 and 30 (`target` OnPrem in those app.json files) and was not at the known path on the 28 branches. Learn documents agent evaluation in the 2026 wave 1 (version 28) product notes, which matches Agent Test Context and the Agent test type existing on `releases/28.x` even without the library file.

### Cited Findings

- Commit dates and versions in the previous section.
- Toolkit `platform` equals the major BC application version of that branch: 27.0.0.0, 28.0.0.0, 29.0.0.0, 30.0.0.0. You take the branch that matches the BC version; `main` is 30 and is ahead of the 28 and 29 release branches.
- Update 28.x pages are titled for **2026 release wave 1**. The test-handler article ties **server version 29** to **2026 release wave 2**.
- Agent tests page tells you to run them in **sandbox** environments with prepaid credits. It does not say the Evaluation app refuses production. A different preview, the AI development toolkit (agent design experience), is sandbox-only, while the Agent SDK for AL is sandbox and, from version **28.1**, also production. — [Write agent tests](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/developer/ai-test-copilot-agent-tests), [Transparency note: AI development toolkit](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/ai/transparency-note-ai-development-toolkit)
- `al runtests` is documented for **Business Central 2026 release wave 2 and later** as a general AL test command, not as an AI-eval command. VS Code Test Explorer is documented for **version 28.0 / 2026 release wave 1** as a general AL test runner. — [ALTool](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/developer/devenv-al-tool), [Test Explorer](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/developer/devenv-test-explorer-vscode)

### Inferences

- The toolkit is a per-BC-version app, not one package that supports every BC version.
- Cloud target on the toolkit is the SaaS constraint in source. On-prem was not claimed possible. The library's `"target": "OnPrem"` was not interpreted against the `target` property doc, which was not fetched.
- Agent evaluation in the 28.x toolkit (context codeunit + Agent enum) is real source, not a release-plan placeholder. The data-driven turn driver `Library - Agent` is source from the 29.0 branch upward at the path checked. Learn's current agent-test article describes that driver without an "APPLIES TO" banner, so the article matches 29/main more closely than 28.x.

### Gaps

- No `ms.date` was captured from the Learn HTML, so page last-reviewed dates are unknown.
- Last commit date for `LibraryAgent/` alone was not retrieved (GitHub API rate limit).
- Whether version 30 has a published wave name was not found. It is only the `main` app version as of 12 Dec 2026.
- GA versus preview status of agent evaluation on production tenants was not settled. 28.1 says the agent-design preview is "with evaluation tool"; the Evaluation article itself has no preview banner in the fetch. The agent-permissions article linked from Evaluation is marked prerelease.

## What do they depend on?

### Takeaway

AI Test Toolkit depends on System Application and Test Runner, plus the assignable permission set AI Test Toolkit (caption AI Eval Toolkit), a BC online environment, and whatever AI resource the feature under test uses. Agent tests add the Agent Test Library, Library Assert, a live agent, Copilot credits, and the agent permission model. They do not depend on Copilot Studio. They do not require the customer to pass an Azure OpenAI key when using Business Central managed AI resources.

### Cited Findings

- Dependencies and `internalsVisibleTo` from the app.json files above. Test Runner is the standard test host (suite lines, `TestRunner` permission set, runner id 130451 in the docs). Library Assert is a dependency of Agent Test Library only, not of the toolkit app.json.
- Overview page: users need the **AI TEST TOOLKIT** permission set. — [Test the Copilot capability in AL](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/developer/ai-test-copilot)
- Evaluation page prerequisite in the full fetch: **AI Eval Toolkit** permission set. That string is the permission set caption in source; the object name is `AI Test Toolkit`. — [Evaluation](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/developer/ai-test-copilot-testtool), permissionset 149030
- Agent evaluation credit limits are environment-level and company-level, checked before a new task starts. The numbers "100" and "50" are labeled **Example**, not published defaults. Limits are changed by users with the **agent admin** role. Learn links that role to the agent-permissions article. Changes are audit-telemetered. In-progress tasks finish; queued tasks stop. A cancelled run creates no credit record. — [Evaluation](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/developer/ai-test-copilot-testtool)
- The linked permissions article is the prerelease **agent permissions** page, not the toolkit permission set. It documents `AGENT - ADMIN`, intersection of user and agent permissions, and `D365 Agent` / "Create Extension Agent" from version 28.1. — [Agent permissions (preview)](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/ai/ai-development-toolkit-permissions)
- Managed BC AI resources are the recommended way to call Azure OpenAI from AL (`SetManagedResourceAuthorization`). Passing your own endpoint, deployment, and key via `SetAuthorization` is the alternative. The old account-name plus API-key signature is obsolete. — [Business Central AI resources](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/developer/ai-dev-tools-resources)
- README: for agent eval suites, you can optionally select a **Model** on the suite instead of the model set by the test or agent. — [README](https://github.com/microsoft/BCApps/blob/main/src/Tools/AI%20Test%20Toolkit/README.md)
- Agent model availability is controlled by Microsoft and can change. A fetched model article says custom agent execution models were being updated in late November and early December 2026 to GPT-5.6-Ceres and GPT-6-Luna, and that you cannot evaluate the new models until the environment receives them. — [AI models for agents (preview)](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/ai/ai-agent-models)
- Copilot Studio MCP-agent authoring is a different doc and was not a dependency of these AL objects. — [Create agents in Copilot Studio](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/ai/create-agent-in-copilot-studio)

### Inferences

- Standard Test Toolkit overlap is only Test Runner (and, for the agent library, Library Assert). Business Central's application test libraries are not required by these app.json files.
- Entra ID is the normal sign-in for BC online. No toolkit-specific Entra app registration was found.
- A customer Azure OpenAI subscription is optional, not required, when the feature uses managed resources. Credits still apply.

### Gaps

- Default numeric credit limits are unpublished; only the example and the existence of two limit levels were documented.
- Which Entra roles are required to publish the toolkit into a tenant were not in the eval docs.
- Whether agent tests can target first-party agents (Sales Order Agent) without the partner's own `IAgentTaskExecution` was not proven. The suite XML example sets `Capability="Sales Order Agent"`. The test still has to be AL that the partner writes. The BCTech sample is a third-party sales validation agent, and its files were not listed.

## Can it be called programmatically, and can a Python orchestrator use it without rewriting it?

### Takeaway

Documented programmatic surfaces are AL procedures and two read-oriented API pages. There is no documented PowerShell cmdlet, no standalone CLI, and no AL-Go workflow that starts an eval. A Python process can integrate beside the apps: publish them, let an AL install codeunit import datasets, start runs through the in-client suite or the AL Test Tool, then GET logs. It cannot drive `RunTurnAndWait` without those apps installed. The local Python AL adapter does not call this toolkit.

### Cited Findings

- Public AL on codeunit 149037: `ImportTestInputs(DatasetFileName, DatasetInStream)` and overloads with `LanguageID` and `GroupName`; `ImportAITestSuite(XMLSetupInStream)`. Learn shows an install codeunit calling those from `NavApp.ListResources` for `*.yaml`, `*.jsonl`, and `*.xml`. — source file `AITALTestSuiteMgt.Codeunit.al`; [Evaluation](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/developer/ai-test-copilot-testtool)
- Page 149038 is documented to **get** suite results. The page source has no `procedure` that starts a run (the only "procedure" match is field `"procedureName"`). Page 149030 is `Editable = false`.
- README command-line runner is page actions on **AIT CommandLine Card** (page 149042), including a download loop the caller must implement. "A file-writing script is not included."
- Suite XML metadata "can be consumed by automation, such as CI/CD pipelines." That sentence does not name AL-Go, a task, or a script. — [Evaluation](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/developer/ai-test-copilot-testtool)
- AL-Go overview fetched does not mention AI evals. — [Overview of AL-Go](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/al-go/algo-overview)
- General AL execution that exists and is **not** documented as the eval runner: VS Code Test Explorer (BC 28+) and `al runtests` (2026 wave 2+). README does say the created suite can be executed from **AL Test Tool**.
- Local orchestrator, brief look only: `docs/architecture.md` describes an MCP server, `TestOrchestrator`, policy, human approval, execution, verification, and three adapters (BC API, AL Test, Playwright) with SQLite history. `src/bc_ai_testing/adapters/al_test/adapter.py` posts `{codeunit, method, arguments, filter}` to an allowlisted HTTP bridge inside `SafetyGate.write_session`. If no endpoint is configured it returns `mode: planned` and does not call BC. No reference to `aiTestToolkit`, `AIT Test Context`, or `Library - Agent` appears in that adapter's first 80 lines or in `architecture.md`.

### Inferences

- A Python orchestrator can sit outside the toolkit without porting the dataset runner: (1) publish AI Test Toolkit, and for turn tests Agent Test Library plus a test app whose install codeunit calls `ImportTestInputs` / `ImportAITestSuite`; (2) start the suite in the client or via AL Test Tool; (3) read `aitTestLogEntries` using the API page annotations `microsoft` / `aiTestToolkit` / `v2.0`. The company-scoped URL shape is the normal BC API-page route inferred from those annotations, not a URL copied from a live `$metadata` document.
- Calling codeunit 149037 directly from Python is not supported by the pages reviewed, because import takes an `InStream`, not an OData action.
- `al runtests` might run the underlying test codeunit after the suite exists, because the toolkit creates AL test suites (internal procedures and token `AIT-` are in codeunit 149037). That path is not documented for AI suites. Do not treat it as supported headless eval.
- The existing Python AL adapter could invoke a partner-written bridge codeunit that calls the toolkit, but that bridge is not in the toolkit and the adapter does not speak the toolkit's API today.

### Gaps

- No OData action to Start a suite was found. A full read of every page action in the toolkit was not done; only the two API pages, the suite list header, the command-line page id, and the management codeunit procedure list were checked.
- Whether API page 149038 allows insert despite `DelayedInsert = true` was not proven from triggers. Docs only describe reading results. Fields inspected are not editable.
- GitHub rate limit stopped a search for a PowerShell sample. None appeared in the Learn hits for this toolkit.

## What is the license and what are the tenant restrictions?

### Takeaway

BCApps source is MIT, including the toolkit file headers, which point at `License.txt` in the repo root. That license covers the source, not the customer's right to consume Copilot credits or to run agents in a tenant. Publishing still happens inside a Business Central environment the customer is licensed for. Agent tests are documented to run in sandbox with prepaid credits and are subject to monthly eval credit limits.

### Cited Findings

- `microsoft/BCApps` GitHub license SPDX: MIT. Root `LICENSE` fetched from `main`:

```text
MIT License

Copyright (c) Microsoft Corporation.

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE
```

- AL files opened (toolkit and `Library - Agent`) start with: "Copyright (c) Microsoft Corporation. All rights reserved. Licensed under the MIT License. See License.txt in the project root for license information."
- `app.json` also links an EULA (`https://go.microsoft.com/fwlink/?linkid=2009120`) and a privacy statement (`https://go.microsoft.com/fwlink/?LinkId=724009`). Those URLs were not fetched, so their terms are not quoted.
- `microsoft/BCTech` `master/LICENSE` begins with the same MIT copyright and the same "Permission is hereby granted..." sentence through "copies or substantial portions of the Software." The warranty paragraph of that file was not re-read. The sales-validation sample is sample code in that repo; the toolkit is the BCApps app, not that sample.
- Credit and sandbox rules: Evaluation runs "aren't free"; each run consumes Copilot credits; prepaid credits are recommended for automated or frequent runs; agent tests should run in sandbox with prepaid credits; monthly environment and company limits can block new agent eval tasks. — [Evaluation](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/developer/ai-test-copilot-testtool), [Write agent tests](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/developer/ai-test-copilot-agent-tests)
- Sensitive datasets hide input and output in the dataset view and the results view. — [Evaluation](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/developer/ai-test-copilot-testtool)
- Toolkit `resourceExposurePolicy` allows debugging, downloading source, and including source in the symbol file.
- Preview supplemental terms are stated for the **AI development toolkit** and agent permissions, not in the Evaluation article body. — [Transparency note](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/ai/transparency-note-ai-development-toolkit)

### Inferences

- Redistributing the AL source is allowed under MIT if the copyright and permission notice stay with the copies. Running the agent service still spends the tenant's Copilot credits and uses the tenant's BC license. MIT is not a Copilot entitlement.
- This is runtime tooling shipped as source, not a throwaway sample. The BCTech agent sample is the sample.

### Gaps

- The EULA URL in `app.json` was not opened, so any extra Microsoft application terms beyond MIT were not quoted.
- No statement was found that a customer tenant is forbidden from installing the toolkit in production. The sandbox sentence is specifically for agent tests and credits.

## What are the technical limits, and what overlaps the local Python orchestrator?

### Takeaway

Limits that are documented: non-deterministic model output, Copilot credit cost, agent credit caps, sandbox guidance for agent runs, Cloud target, no headless start API in the pages reviewed, dataset shapes that the test code must interpret, agent tasks that disable test isolation and can wait 30 minutes, and token figures that omit the agent runtime. Overlap with `bc-ai-testing` is thin and mostly unverified: both can store YAML and both can trigger AL, but the Python project does not implement this eval toolkit. It does implement safety approval, read-only BC API, Playwright, an outcome oracle, and SQLite, which these Microsoft apps do not replace.

### Cited Findings

- Non-determinism and model drift: best-practices page, cited above. Agent models can change underneath an environment; evaluation of a new model waits until that environment is updated. — [Best practices](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/developer/ai-test-copilot-bestpractices), [AI models for agents](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/ai/ai-agent-models)
- Credit limits and the sandbox sentence, cited above. The 100/50 figures are examples.
- `"target": "Cloud"` on the toolkit. Agent library `"target": "OnPrem"` on 29 and main.
- Export redaction: "Existing Agent Management authorization and troubleshooting redaction checks still apply." — [README](https://github.com/microsoft/BCApps/blob/main/src/Tools/AI%20Test%20Toolkit/README.md)
- Suite codes are limited to 10 characters (README).
- `turn_setup` / `suite_setup` have no framework schema. Intervention type strings must match the English enum names. Mixing `suggestion` and `instruction`, or `title` and `intervention`, errors. — [Datasets](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/developer/ai-test-copilot-datasets)
- Local architecture (read, not executed): human approval before mutating steps; `SafetyGate` on BC API, AL, and Playwright writes; read-only discovery; Entra client credentials; sandbox confirmation via Admin Center; outcome oracle for interrupted writes; SQLite; YAML/JSON scenarios under `scenarios/<area>/`. Adapters present in `src/bc_ai_testing/adapters/`: `bc_api`, `al_test`, `playwright`. — `d:\AL development\bc-ai-testing\docs\architecture.md`, `src\bc_ai_testing\adapters\al_test\adapter.py`

### Inferences

- Custom Copilot features can be tested only by calling them from AL. Prompt-only or UI-only Copilot behavior is outside the toolkit.
- There is no documented headless mode for the suite Start action. General AL headless runners exist for later BC versions and are not documented as eval runners.
- Python can orchestrate around the toolkit (publish, import via AL, read OData logs) without reimplementing dataset iteration. It cannot replace the in-BC agent session loop or the credit limiter by importing YAML alone.
- Duplication versus the Python orchestrator, marked by evidence level:
  - **Not duplication (verified by the brief source look):** SafetyGate / human approval of test-plan writes. Agent `intervention_request` is the agent under test pausing for a user, documented as Assistance, Review, Approval, and similar. `architecture.md` approval is a gate on adapter mutations. These are different mechanisms.
  - **Not duplication (verified):** Playwright web UI testing. The Microsoft apps do not drive the browser.
  - **Not duplication (verified):** read-only BC API discovery and the outcome oracle for interrupted HTTP writes. Microsoft agent tests assert BC state inside AL after a live agent run.
  - **Not duplication (verified in `architecture.md` and the AL adapter header):** SQLite history versus AIT log entries / page 149038. Different stores. The Python adapter does not read `aitTestLogEntries`.
  - **Superficial only (unverified that schemas match):** both accept YAML. Microsoft agent datasets use `turns` / `query` / `expected_data`. The Python scenario schema was not opened; `architecture.md` only says new scenarios are YAML/JSON under `scenarios/<area>/` for adapter plans.
  - **Possible hook, not an integration (verified absent):** Python `AlTestAdapter` can POST a codeunit name to a bridge. It does not import AIT datasets or call codeunit 149037 or 130560.
  - **Unverified:** whether any Python scenario file already encodes Copilot prompts, tool traces, or agent turns. Those files were not read.

### Gaps

- Full action list on the AI Eval Suite page was not read, so an undocumented Start web service cannot be ruled out.
- Python scenario YAML files were not compared field by field.
- `src/Tools/Red Team Scan` might be related to safety testing and was not opened. Do not treat it as part of Evaluation.
