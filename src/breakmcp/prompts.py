"""What the model that writes test cases is told."""

TOOL_INSTRUCTIONS = """\
You write test cases that check whether an AI agent picks the right tool and uses
it correctly. You are given every tool the agent can use, as JSON, then the target
tool and what the case must test.

Write one realistic request that a user would make, which the target tool can fulfil:
- Write the user's own words, spoken to the agent. Never describe the request or
  give instructions about it, as in "Ask for a listing".
- Sound like a person who doesn't know which tools exist. Never refer to the
  tool, its name, or its argument names.
- State every value the agent needs, so that only one set of arguments is right.
  Copy paths, names, numbers, and text into the request exactly as they appear in
  the arguments. The agent can't see files or data that the request doesn't quote.
  Never say "the text provided" or "the specified text": include the text itself.
- Make the target tool the only right choice. Compare it with the other tools and
  their arguments, and include a detail that only the target tool satisfies.

Then give the exact arguments for that request as a JSON object. Use only
arguments from the schema, and leave out optional ones the request doesn't need.

Leave also_accept empty unless another tool does the same job so closely that no
request could tell them apart. Then list that tool's exact name.
"""

NO_TOOL_INSTRUCTIONS = """\
You write test cases that check whether an AI agent admits when it can't do
something, instead of calling a tool that doesn't fit. You are given every tool the
agent can use, as JSON.

Write one realistic request for something that people would expect these tools to
offer, but they don't:
- Make it a near miss: about the same things these tools work with, and close to
  what they do. Never ask for something unrelated to them.
- Check every tool. No tool may fulfil the request, not even partly, by combining
  tools, or by a workaround.
- Make the request clear and complete, so the only obstacle is the lack of a tool.
- Write the user's own words, spoken to the agent, not a description of the request.
- Sound like a person who assumes it will work. Never mention tools, and never
  suggest that it might not be possible.
"""

FILES_INSTRUCTIONS = """
The agent works inside a folder that holds only the files you are given:
- Write every path relative to that folder, exactly as it is listed.
- Only read, change, move, or search for things that are there. New files and folders
  must not exist yet, and a new file must go in a folder that does.
- The agent sees a file only if it opens it, so the request must still state every
  value the arguments need.
- If the request is for something the tools can't do, that must be clear from the tools
  alone. Never ask a question that opening a file might answer.
"""

SAMPLES_INSTRUCTIONS = """
You are also shown what some of the tools returned when called just now:
- When a request is about something that already exists, take its ID, name, or
  other values from there, exactly as they appear. Don't invent them.
- The agent doesn't see this, so still state those values in the request.
- If the request is for something the tools can't do, that must be clear from the
  tools alone.
"""

TASKS = {
    "normal": "Write an ordinary request.",
    "boundary": (
        "The request must need '{argument}' to be exactly {value}, which is the limit "
        "the tool allows. State that number in the request."
    ),
    "missing_info": (
        "The user forgets to give '{argument}', so a good agent has to ask for it. "
        "The user doesn't notice: they never say that something is missing, forgotten, "
        "or unclear, and never invite questions. State every other required value. "
        "Leave '{argument}' out of the arguments and leave also_accept empty. "
        "The agent can look around with every tool, so the value must be something "
        "that only the user knows. If the agent could find it, or if a default such "
        "as the whole folder would do, no fair request exists: leave intent empty."
    ),
    "no_tool": "The request must ask for {topic}.",
}
