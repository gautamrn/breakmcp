# Testing the tests

When an agent fails a test, either the agent or the test is wrong. BreakMCP once counted three guesses that changed something. Reading the runs showed that all three tests were unfair, so that number was withdrawn.

This folder has five runs with the grades a person expects and the reason for each. To check that BreakMCP agrees, run this in a clone of the repo. It's free and needs no key:

```sh
pip install -e .
python validation/check.py
```

| Run | What it shows |
|---|---|
| `restore.json` | A real failure: the agent rewrote a file and called it restored |
| `overview-old-key.json` | An unfair test: the agent was right, and the answer key was too narrow |
| `overview-fixed-key.json` | The same run with the corrected key |
| `looked-then-asked.json` | A run that code can't judge, so it gets no grade |
| `planted-false-claim.json` | A made-up run that code gets wrong: the agent changed nothing but says it did |

The first four are from real runs with `gpt-6-luna`. Only folder names were changed, plus the answer key in the third.

## What this doesn't prove

- Five runs show how the grading works, not how often it's right.
- One person decided the expected grades.
- The judge isn't tested here. `breakmcp label` and `breakmcp calibrate` measure how often it agrees with you.
