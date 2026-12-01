# Governance checklist for a workplace assistant (GDPR and EU AI Act)

A reusable checklist for putting an assistant in front of staff, written for the design pattern in this repository: answers
come from pre-computed files through a fixed lookup, and no model writes the answers. It is a template to complete for a
specific deployment, **not legal advice and not an assessment of any particular organisation or system**. Have a data protection
officer or legal adviser review the completed version.

## 1. Describe the system in four lines
- What it shows, to whom, and what it can and cannot do (read-only? takes actions?).
- Whether any model generates text, and if so where it runs and what data it receives.
- What it logs.
- Who decides anything that affects a person (pay, targets, discipline): it should never be the assistant.

## 2. Data map (fill one row per category)
| Data category | Whose | Where it is stored | Why it is needed | Retention |
|---|---|---|---|---|
| Identity and access (login, name, role) | Users | | Show a user their own items | |
| Work data the user is entitled to see | Users, customers, stores | | The answers themselves | |
| Individual performance data (targets, scores) | Users | | Only if the assistant displays it | |
| Questions typed or spoken, timestamps, clicks | Users | | Quality and adoption measurement | |
| Free text written by other people (notes) | Anyone named in it | | Only if the assistant repeats it | |
| Audio | Users and bystanders | | Only for voice; prefer not to keep it | |

## 3. GDPR checklist
1. **Roles.** Who is controller, who are processors (hosting, collaboration platform, any model provider), and where does data go? If there is no model in the answer path, say so explicitly: it removes a transfer.
2. **Purpose and lawful basis.** State the purpose for the answers and, separately, for the logs (measuring adoption is a second purpose).
3. **Minimisation.** Does each answer use only data the user needs? Can reports on usage count users without naming them?
4. **Access control.** Is "own data only" enforced by the platform (row-level security) or only by a filter in the application? A filter is a weaker control; record the gap and the date it will close.
5. **Free text.** If the assistant repeats notes written by others, give writers a rule (roles, not names) and consider filtering.
6. **Retention and deletion.** A period for each log and file, and who deletes.
7. **Transparency.** Tell users what is logged, why, and how answers are produced. Check whether employee-representative consultation applies.
8. **DPIA screening.** Complete one when the system combines any of: evaluation or scoring of individuals, systematic monitoring of staff, large-scale processing, new technology. Record the outcome either way.
9. **Rights.** Can you find and delete one person's logs on request?

## 4. EU AI Act decision path (verify dates and current guidance before relying on it)
1. **Is it an "AI system"?** The definition turns on a system that infers from input how to generate outputs. A fixed lookup over pre-computed templates, with no learning or inference, is generally treated as a rules-based system outside the definition, but write the reasoning down. If any generative or learned component is added, redo this.
2. **Prohibited practices?** Confirm none apply (for example, emotion recognition in the workplace).
3. **High-risk?** Systems used to monitor or evaluate workers' performance or behaviour, or to allocate tasks based on individual behaviour, fall in the employment area of the high-risk list. If the assistant displays a person's own performance figures, decide and record whether it "evaluates" them or only shows figures computed elsewhere. If high-risk applies you need a risk management system, data governance, logging, human oversight, accuracy and robustness evidence, and instructions for deployers.
4. **Transparency.** If users interact with an AI system they must be told. Make the first message say plainly that this is an automated assistant.
5. **AI literacy.** Staff who operate or rely on AI systems need a sufficient level of literacy: a short guide is the proportionate step.

## 5. Controls this design gives you (evidence to attach)
| Risk | Control | Evidence |
|---|---|---|
| Wrong or invented figures | No generated numbers; reconciliation gate against the source before files are published | Reconciliation report |
| Drift between versions | One rule set generated into every front end; a golden set of expected answers | Golden-set results per release |
| Unaccountable actions | Actions are proposed and need a named approver | Approval log |
| Silent failure | Fixed error reply, stale-data warning, run history | Logs |
| Unexplained decisions | Every answer traceable to the files and rules that produced it | Build manifest |

## 6. Sign-off record
Reviewer, date, decisions taken on each numbered item above, and the date for the next review (at minimum whenever a model
or a new data category is added).
