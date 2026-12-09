import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { Message, Selection, State, Workflow } from '../types';

const { sendMessage } = vi.hoisted(() => ({ sendMessage: vi.fn() }));
vi.mock('../api', () => ({ sendMessage }));

import Chat from './Chat';

function state(id: string, name: string, kind: State['kind'], extra: Partial<State> = {}): State {
  return {
    id,
    name,
    kind,
    position: { x: 0, y: 0 },
    model: null,
    temperature: null,
    tools: [],
    max_turns: null,
    effort: null,
    prompt: '',
    subworkflow: null,
    transitions: [],
    children: [],
    collapsed: false,
    ...extra,
  };
}

function codeReview(messages: Message[] = []): Workflow {
  const reviewer = state('reviewer', 'Reviewer', 'agent');
  return {
    id: 'code-review',
    name: 'Code review',
    updated: 0,
    settings: { default_model: 'claude-sonnet-4-5', max_iterations: 10, mode: 'sequential', default_effort: null },
    states: [
      state('start', 'Start', 'initial', { transitions: [{ event: '', target: 'planner', cond: '' }] }),
      state('planner', 'Planner', 'agent', { transitions: [{ event: 'plan.ready', target: 'developer', cond: '' }] }),
      state('developer', 'Developer', 'agent'),
      state('review', 'Review', 'subworkflow', { children: [reviewer] }),
      state('end', 'End', 'final'),
    ],
    messages,
  };
}

const MESSAGES: Message[] = [
  { role: 'user', text: 'Add a reviewer after {{developer}}' },
  { role: 'assistant', text: 'I added {{reviewer}} after {{developer}}.' },
];

interface Options {
  workflow?: Workflow;
  selection?: Selection;
}

function renderChat({ workflow = codeReview(MESSAGES), selection = null }: Options = {}) {
  const onSelect = vi.fn();
  const onReload = vi.fn();
  const view = render(
    <Chat workspace="dev" workflow={workflow} selection={selection} onSelect={onSelect} onReload={onReload} />,
  );
  return { ...view, onSelect, onReload };
}

function deferred<T>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>((res) => {
    resolve = res;
  });
  return { promise, resolve };
}

const prompt = () => screen.getByRole('textbox');
const sendButton = () => screen.getByRole('button', { name: 'Send' });
const context = (container: HTMLElement) => container.querySelector('#chatCtx') as HTMLElement;
const messageBoxes = (container: HTMLElement) => Array.from(container.querySelectorAll('#msgs .msg'));
const WAITING = 'The assistant is editing the workflow…';

beforeEach(() => {
  sendMessage.mockReset();
});

describe('Chat', () => {
  it('shows the workflow name as title and its messages with chips', async () => {
    const { container, onSelect } = renderChat();

    expect(container.querySelector('#chatTitle')).toHaveTextContent('Code review');
    const [user, assistant] = messageBoxes(container);
    expect(user).toHaveClass('msg', 'user');
    expect(user).toHaveTextContent('Add a reviewer after ◆Developer');
    expect(assistant).toHaveClass('msg', 'assistant');
    expect(within(assistant as HTMLElement).getByText('Assistant')).toHaveClass('who');
    const chips = assistant.querySelectorAll('span.chip');
    expect(Array.from(chips).map((chip) => chip.textContent)).toEqual(['◆Reviewer', '◆Developer']);

    await userEvent.click(chips[0]);
    expect(onSelect).toHaveBeenCalledWith({ type: 'state', id: 'reviewer' });
  });

  it('shows an error message of the workflow as a system message', () => {
    const { container } = renderChat({
      workflow: codeReview([{ role: 'error', text: 'Network unreachable' }]),
    });

    const [error] = messageBoxes(container);
    expect(error).toHaveClass('msg', 'system');
    expect(error).toHaveTextContent('Network unreachable');
  });

  it('says the context is the whole workflow when nothing is selected', () => {
    const { container } = renderChat();

    expect(context(container)).toHaveTextContent(/^Context: whole workflow$/);
  });

  it('says the requests target the selected state, shown as a selected chip', () => {
    const { container } = renderChat({ selection: { type: 'state', id: 'reviewer' } });

    expect(context(container)).toHaveTextContent(/^Context: ◆Reviewer — your requests target this state$/);
    expect(context(container).querySelector('span.chip')).toHaveClass('sel');
  });

  it('names the event, the source and the target of the selected transition', () => {
    const { container } = renderChat({ selection: { type: 'transition', from: 'planner', idx: 0 } });

    expect(context(container)).toHaveTextContent(/^Context: transition plan\.ready \(Planner → Developer\)$/);
  });

  it('shows the hint when the workflow has no message', () => {
    const { container } = renderChat({ workflow: codeReview([]) });

    expect(messageBoxes(container)).toHaveLength(0);
    expect(container.querySelector('#msgs .empty')).toHaveTextContent(
      'Describe the workflow you want to build. E.g. "An agent searches sources, another writes, a human validates."',
    );
  });

  it('disables the send button while the input is empty', async () => {
    renderChat();

    expect(sendButton()).toBeDisabled();
    await userEvent.type(prompt(), '   ');
    expect(sendButton()).toBeDisabled();
    await userEvent.type(prompt(), 'Be stricter');
    expect(sendButton()).toBeEnabled();
  });

  it('sends the text with the selection on Enter, waits for the answer, shows it, then reloads the workflow', async () => {
    const answer = deferred<Message[]>();
    sendMessage.mockReturnValue(answer.promise);
    const selection: Selection = { type: 'state', id: 'reviewer' };
    const { container, onReload } = renderChat({ workflow: codeReview([]), selection });

    await userEvent.type(prompt(), 'Be stricter on tests{Enter}');

    expect(sendMessage).toHaveBeenCalledTimes(1);
    expect(sendMessage).toHaveBeenCalledWith('dev', 'code-review', 'Be stricter on tests', selection);
    expect(prompt()).toHaveValue('');
    expect(sendButton()).toBeDisabled();
    expect(screen.getByText(WAITING)).toBeInTheDocument();
    expect(screen.getByText('Be stricter on tests')).toHaveClass('msg', 'user');
    expect(onReload).not.toHaveBeenCalled();

    await userEvent.type(prompt(), 'Add a tester');
    expect(sendButton()).toBeDisabled();

    answer.resolve([
      { role: 'user', text: 'Be stricter on tests' },
      { role: 'assistant', text: 'I made {{reviewer}} stricter.' },
    ]);

    const reply = await screen.findByText(/I made/);
    expect(reply).toHaveClass('msg', 'assistant');
    expect(reply.querySelector('span.chip')).toHaveTextContent('Reviewer');
    expect(screen.queryByText(WAITING)).toBeNull();
    expect(onReload).toHaveBeenCalledTimes(1);
    expect(messageBoxes(container)).toHaveLength(2);
    expect(sendButton()).toBeEnabled();
  });

  it('sends the text on a click on "Send"', async () => {
    sendMessage.mockResolvedValue([]);
    const { onReload } = renderChat();

    await userEvent.type(prompt(), 'Add a tester');
    await userEvent.click(sendButton());

    expect(sendMessage).toHaveBeenCalledWith('dev', 'code-review', 'Add a tester', null);
    expect(prompt()).toHaveValue('');
    await vi.waitFor(() => expect(onReload).toHaveBeenCalledTimes(1));
  });

  it('adds a new line on Shift+Enter and sends nothing', async () => {
    renderChat();

    await userEvent.type(prompt(), 'First line{Shift>}{Enter}{/Shift}second line');

    expect(prompt()).toHaveValue('First line\nsecond line');
    expect(sendMessage).not.toHaveBeenCalled();
  });

  it('shows the error of send_message as a system message', async () => {
    sendMessage.mockRejectedValue(new Error('Set METAAGENTIC_MODEL to choose the model of the assistant.'));
    const { container } = renderChat({ workflow: codeReview([]) });

    await userEvent.type(prompt(), 'Be stricter on tests{Enter}');

    const error = await screen.findByText('Set METAAGENTIC_MODEL to choose the model of the assistant.');
    expect(error).toHaveClass('msg', 'system');
    expect(screen.queryByText(WAITING)).toBeNull();
    expect(messageBoxes(container).map((box) => box.textContent)).toEqual([
      'Be stricter on tests',
      'Set METAAGENTIC_MODEL to choose the model of the assistant.',
    ]);
  });
});
