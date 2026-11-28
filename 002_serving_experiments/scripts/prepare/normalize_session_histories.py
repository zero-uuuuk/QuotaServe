"""Build per-turn prompts and reference outputs from one source session."""

import json

AGENT_INSTRUCTION = "You are an autonomous terminal agent. Continue the task using the trajectory context."


def sharegpt_turns(row, turns):
    messages = row.get("conversations") or []
    if (
        len(messages) % 2
        or len(messages) < turns * 2
        or not all("value" in message for message in messages)
    ):
        return []

    messages = messages[: turns * 2]
    history = []
    requests = []
    for user, answer in zip(messages[::2], messages[1::2]):
        user_message = {"role": "user", "content": str(user["value"])}
        output = str(answer["value"])
        requests.append(dict(messages=history + [user_message], output_text=output))
        history.extend([user_message, {"role": "assistant", "content": output}])
    return requests


def terminalbench_turns(row, turns):
    steps = json.loads(row["steps"]) or []
    step_records = []
    tool_steps = []
    for index, step in enumerate(steps):
        text = str(step.get("msg") or "").strip()
        observation = str(step.get("obs") or "").strip()
        source = str(step.get("src", "user")).lower()
        if source == "agent":
            if step.get("tools"):
                tool_steps.append(index)
                tools = "[Tool calls]\n" + json.dumps(step["tools"], ensure_ascii=False)
                text = f"{text}\n\n{tools}" if text else tools
            text = text or json.dumps(step, ensure_ascii=False)
            messages = [{"role": "assistant", "content": text}]
            if observation:
                messages.append({"role": "user", "content": f"Observation:\n{observation}"})
        else:
            messages = [
                {
                    "role": "system" if source == "system" else "user",
                    "content": text or json.dumps(step, ensure_ascii=False),
                }
            ]
        step_records.append((text, messages))

    if not tool_steps:
        return []
    for index in range(tool_steps[-1] + 1, len(steps)):
        step = steps[index]
        if (
            str(step.get("src", "user")).lower() == "agent"
            and str(step.get("msg") or "").strip()
            and step.get("tools") is None
            and step.get("obs") is None
        ):
            tool_steps.append(index)
            break
    if len(tool_steps) < turns:
        return []

    requests = []
    for source_index in tool_steps[:turns]:
        messages = [
            {"role": "system", "content": AGENT_INSTRUCTION},
            {"role": "user", "content": f"task: {row.get('task_name', '')}"},
        ]
        for _, previous in step_records[:source_index]:
            messages.extend(previous)
        requests.append(dict(messages=messages, output_text=step_records[source_index][0]))
    return requests
