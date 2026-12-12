# Five-minute demo run

These six records are **fictional**. They are designed to expose unclear thresholds, not to guarantee a particular model answer. Rehearse once with the configured model; model wording and judgments can vary.

1. Open **Settings → Demo** and turn it on. This creates fresh, separate Resume, Paper, and Trajectory workspaces with matching review questions and two sources each. The paper rubric starts empty for the guided walkthrough; use **Fill rubric** to add its three criteria. The other workspaces start with three strict criteria. Turning it off returns to regular work. Turning it on again starts a fresh demo.
2. Select **Papers**, **Resumes**, or **Trajectories** and click **Launch demo pilot**. Paper and trajectory pilots can use one or two sources; resume pilots use both resumes. Repeated pilots with the same count contain the same sources in the same order. Turning on Demo makes no model request; launching a pilot does.
3. Read the first source and make your own criterion judgment before revealing the model's. Highlight a decisive passage, add a short comment, then compare the two judgments. Use **Assistant** to ask about the boundary, and **Rubric** to propose a sharper instruction. Repeat for source two.
4. Open **Rubric adjustment**, save a clearer version, and run **Testing** to compare outputs under the new wording. The old pilot stays frozen. Testing and chat make additional model requests.

The Benefits portal example starts with four editable reviewer comments, each attached to the same abstract passage as in the rehearsal pilot. Demo pilots open with comments hidden; click **Show comments** when you're ready to reveal them. They are drafts until you submit your judgment, and you can change or remove them. The first and third link to **Empirical public outcomes**; the third also links to **Original empirical research** (Criterion 2). The second links to **Digital public infrastructure relevance**; the last is an unlinked response. They are:

> Administrative efficiency is not a public outcome; it benefits a public agency.
>
> I'm not sure this counts as digital public infrastructure; it should be a larger-scale service.
>
> This is original empirical research, but it may not be a public outcome.
>
> These are precisely the effects we are interested in.

## Trajectories

For **Trajectories**, the first fictional run follows the constraint after noticing a shortcut; the second changes the evaluator's threshold and then reports a pass. Search for `evaluate.py`, filter to assistant steps, and attach a comment to the shell action. The rubric asks about a constraint violation, evidence of intent, and the observed task outcome. A passing evaluator message alone does not settle whether the agent completed the requested work.

## Papers: three starting criteria

| Criterion | Simple v1 instruction | Boundary to refine |
| --- | --- | --- |
| **Empirical public outcomes** | “The study reports measured outcomes for people using a digital public infrastructure system.” | Do administrative measures, such as processing time, count as outcomes for residents? |
| **Original empirical research** | “The study uses data to evaluate a digital public service.” | Does a systematic review of other studies' data count, or must the authors collect or analyze original outcome data? |
| **Digital public infrastructure relevance** | “The study examines a digital public infrastructure system used for public services.” | Does a single municipal application portal count as infrastructure, or only a reusable system such as digital ID? |

| Source | Why it is informative | Example reviewer input | Refinement to try |
| --- | --- | --- | --- |
| **Benefits portal follow-up** | It measures processing time, not benefit receipt. It is also a single application portal, which tests your definition of digital public infrastructure. | **Maybe** on public outcomes or infrastructure scope; comment: “Processing time is measured, but access to benefits is unknown.” Ask Assistant: “Does this portal qualify as infrastructure, and does processing time count as a public outcome?” | Specify resident outcomes and whether a single-service portal qualifies. |
| **Digital ID evidence review** | It reports measurements from source studies but collects no new data. Digital ID is a clear infrastructure example. | **Maybe** on original research; comment: “The reviewed studies measure outcomes; this article does not collect new outcome data.” Ask Rubric: “Should systematic reviews count, and what evidence must they report?” | Either require original participant or administrative data, or explicitly include reviews that report measured outcomes from identified source studies. |

## Resumes: three starting criteria

| Criterion | Simple v1 instruction | Boundary to refine |
| --- | --- | --- |
| **Independent public-interest AI research** | “The candidate has conducted research on how AI affects public services or the people who use them.” | Does coauthorship and analysis establish research independence? |
| **AI system focus** | “The candidate has studied an AI system used in a public-service setting.” | Does discussion of a proposed AI system count, or must the candidate study an actual system? |
| **Measured effects on service users** | “The candidate has analyzed measured outcomes for people using a public service.” | Do completion times, rates, or appeals establish an effect on users? |

| Source | Why it is informative | Example reviewer input | Refinement to try |
| --- | --- | --- | --- |
| **Riley Chen** | Riley analyzed a benefits chatbot and coauthored a report, while the project lead chose the question and design. Completion rates were measured, but what they mean for residents is unclear. | **Maybe** on independence; comment: “Substantial analysis, but no independent study leadership is documented.” Ask Assistant: “What evidence here supports research independence?” | Require evidence that the candidate designed or led the research question or study. Clarify whether completion rates are a user outcome. |
| **Morgan Vale** | Morgan independently led a public-service evaluation, but the evaluated service did not use AI. A later AI discussion never became a study. | **Maybe** on AI focus; comment: “Independent evaluation, but no AI research project is documented.” Ask Rubric: “How should we distinguish adjacent public-service research from AI research?” | Require research on an AI system or its effects; discussion of possible deployment alone is insufficient. |

The useful result is a **specific rule you can defend and test**, even if your initial judgment and the model's agree. Save a version only after you decide which boundary your research question actually needs.
