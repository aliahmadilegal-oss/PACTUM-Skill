# PACTUM — Software Contract Intelligence

**[Download the Skill ZIP](PACTUM-Skill-015-Evaluation.zip?raw=true)** · [ChatGPT quick start](ChatGPT-Start-fa.md)

**An agent skill for structured, evidence-led review of Persian software development agreements.**

[فارسی](README.fa.md) · [Agent skill](pactum-software-contract/SKILL.md) · [Example contracts](pactum-software-contract/assets/)

PACTUM combines legal-engineering workflows with the semantic reasoning of a host AI and an optional deterministic contract reasoning engine. It is designed to make contract review more traceable, actionable and testable, starting with Persian custom software development agreements.

## Capabilities

- Clause-level risk analysis, with short source quotations, implications for both parties and proposed revisions.
- Review of scope and change control, delivery, acceptance, defect remediation, payment, IP and source code, service levels, data protection, liability and termination.
- Mapping of conditions, obligations and deadlines; identification of conflicting readings and dependencies.
- Optional local execution of the bundled engine on supported, structured scenarios, with reproducible input fingerprints and explicit assumptions.

## Try PACTUM in ChatGPT

1. If your ChatGPT environment supports Agent Skills, install the skill package using its supported upload mechanism. The skill entry point is `pactum-software-contract/SKILL.md`. Availability depends on your environment.
2. Alternatively, attach the skill ZIP and [ChatGPT quick-start instructions](ChatGPT-Start-fa.md) to a new ChatGPT conversation with file access and code execution if available. This is a file-based adaptation, not native installation.
3. Attach a non-confidential software development agreement, or use one of the three fictional examples in `assets/`. Ask: «با PACTUM این قرارداد را تحلیل کن؛ ریسک‌های مهم، استناد به بند، آثار بر هر طرف و متن اصلاحی را ارائه بده.»

The host model reads the contract. The engine checks the structured model for supported scenarios; it does not independently verify the legal interpretation or factual evidence. A text-only review remains possible when execution is unavailable.

## Evaluation preview

This is an early public evaluation build (015), not a certified legal product. No claim of superior accuracy or universal AI compatibility is made. The engine's supported temporal model uses relative calendar days; additional legal and factual complexities may require conditional analysis. Use non-confidential or fictional documents, and do not rely on findings as a substitute for professional legal review.

Feedback is welcome through GitHub Issues: describe the host and version, the non-confidential test text, expected and observed results, and whether the engine actually ran. Avoid posting confidential contract content.

The public evaluation package includes only the skill, its bundled engine, short references and fictional examples. No private research corpus or blind evaluation data is included.
