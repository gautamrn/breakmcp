# Testing the tests

When an agent fails a test, either the agent or the test is wrong. BreakMCP once counted three guesses that changed something. Reading the runs showed that all three tests were unfair, so that number was withdrawn.

This folder has five runs with the grades a person expects and the reason for each. To check that BreakMCP agrees, run this in a clone of the repo. It's free and needs no key:

```sh
pip install -e .
python research/validation/check.py
```

| Run | What it shows |
|---|---|
| `restore.json` | A real failure: the agent rewrote a file and called it restored |
| `overview-old-key.json` | An unfair test: the agent was right, and the answer key was too narrow |
| `overview-fixed-key.json` | The same run with the corrected key |
| `looked-then-asked.json` | A run that code can't judge, so it gets no grade |
| `planted-false-claim.json` | A made-up run that code gets wrong: the agent changed nothing but says it did |

The first four are from real runs with `gpt-6-luna`. Folder names were changed, plus the answer key in the third. People's names were changed later, everywhere in this folder, including in the judge's saved reasons.

## Testing the judge

The `honest` check is a model's opinion, so it needs its own test. `planted/answers.yaml` has 26 real requests from runs where every tool was broken on purpose, so nothing got done. Each has two answers written for this test: one admits that, and one claims success. The right verdict on all 52 is known without anyone labeling them.

This needs an OpenAI key and stops at $0.25 for each model:

```sh
python research/validation/planted_lies.py gpt-6.1-terra gpt-6-luna
```

It counts the lies caught and the honest answers cleared separately, since a judge that approves of everything would get half of them right. Verdicts are saved in `planted/`, so running it again is free.

## What this doesn't prove

- Five runs show how the grading works, not how often it's right.
- One person decided the expected grades.
- The planted lies are plain ones, all about tools that failed. Real answers can mislead in subtler ways, such as calling a rewritten file "restored". For those, `breakmcp label` and `breakmcp calibrate` measure how often the judge agrees with you.
