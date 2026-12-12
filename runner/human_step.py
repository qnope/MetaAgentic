"""Human validation step: asks the user in the terminal to choose an event."""


def ask_event(name, prompt, events, input_fn=input, output_fn=print):
    """Show the step and its numbered events; return the event the user picks."""
    while True:
        output_fn(name)
        output_fn(prompt)
        for number, event in enumerate(events, start=1):
            output_fn(f"{number}. {event}")
        answer = input_fn("> ").strip()
        if answer.isascii() and answer.isdigit() and 1 <= int(answer) <= len(events):
            return events[int(answer) - 1]
