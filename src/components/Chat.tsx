// The chat column of the prototype: title, context line, messages, composer.
import { useState, type KeyboardEvent, type ReactNode } from 'react';
import { sendMessage } from '../api';
import { findState } from '../tree';
import type { Message, Selection, Workflow } from '../types';
import { RichText } from './RichText';

export interface ChatProps {
  /** The id of the workspace of the open workflow. */
  workspace: string;
  workflow: Workflow;
  selection: Selection;
  onSelect: (selection: Selection) => void;
  /** Asks for the open workflow to be loaded again, after the assistant answered. */
  onReload: () => void;
}

/** The messages shown after those of the workflow, until the workflow holding them is loaded again. */
interface LocalMessages {
  /** The messages of the workflow when the local ones were added. */
  base: Message[];
  messages: Message[];
}

const WAITING = 'The assistant is editing the workflow…';

export default function Chat({ workspace, workflow, selection, onSelect, onReload }: ChatProps) {
  const [text, setText] = useState('');
  const [waiting, setWaiting] = useState(false);
  const [local, setLocal] = useState<LocalMessages | null>(null);

  const base = workflow.messages;
  const messages = local?.base === base ? [...base, ...local.messages] : base;
  const selected = selection?.type === 'state' ? findState(workflow.states, selection.id) : null;
  const canSend = text.trim() !== '' && !waiting;

  async function send() {
    const message = text.trim();
    if (!message || waiting) return;
    const sent: Message = { role: 'user', text: message };
    setText('');
    setWaiting(true);
    setLocal({ base, messages: [sent] });
    try {
      const answer = await sendMessage(workspace, workflow.id, message, selection);
      setLocal({ base, messages: answer });
      onReload();
    } catch (error) {
      const reason = error instanceof Error ? error.message : String(error);
      setLocal({ base, messages: [sent, { role: 'error', text: reason }] });
    } finally {
      setWaiting(false);
    }
  }

  function onKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === 'Enter' && !event.shiftKey) {
      event.preventDefault();
      void send();
    }
  }

  const richText = (value: string) => (
    <RichText text={value} states={workflow.states} selection={selection} onSelect={onSelect} />
  );

  return (
    <section className="chat">
      <div className="chat-h">
        <div className="title" id="chatTitle">
          {workflow.name}
        </div>
        <div className="ctx" id="chatCtx">
          <ChatContext workflow={workflow} selection={selection} richText={richText} />
        </div>
      </div>
      <div className="msgs" id="msgs">
        {messages.length === 0 && !waiting ? (
          <div className="empty">
            Describe the workflow you want to build.
            <br /> <br />
            <span className="muted">E.g. "An agent searches sources, another writes, a human validates."</span>
          </div>
        ) : (
          <>
            {messages.map((message, index) => (
              <div key={index} className={`msg ${message.role === 'error' ? 'system' : message.role}`}>
                {message.role === 'assistant' && <div className="who">Assistant</div>}
                {richText(message.text)}
              </div>
            ))}
            {waiting && <div className="msg assistant typing">{WAITING}</div>}
          </>
        )}
      </div>
      <div className="composer">
        <textarea
          id="prompt"
          placeholder="Describe or change the workflow… (Enter to send, Shift+Enter for a new line)"
          value={text}
          onChange={(event) => setText(event.target.value)}
          onKeyDown={onKeyDown}
        />
        <div className="row">
          <span id="composerHint">{selected ? `Target: ${selected.name}` : ''}</span>
          <button className="btn primary" id="send" disabled={!canSend} onClick={() => void send()}>
            Send
          </button>
        </div>
      </div>
    </section>
  );
}

interface ChatContextProps {
  workflow: Workflow;
  selection: Selection;
  richText: (value: string) => ReactNode;
}

/** The line that says what the requests of the user target: the selected state, transition or the whole workflow. */
function ChatContext({ workflow, selection, richText }: ChatContextProps) {
  const states = workflow.states;
  if (selection?.type === 'state' && findState(states, selection.id)) {
    return <>Context: {richText(`{{${selection.id}}}`)} — your requests target this state</>;
  }
  if (selection?.type === 'transition') {
    const source = findState(states, selection.from);
    const transition = source?.transitions[selection.idx];
    if (source && transition) {
      return (
        <>
          Context: transition <b>{transition.event}</b> ({source.name} → {findState(states, transition.target)?.name ?? transition.target})
        </>
      );
    }
  }
  return <>Context: whole workflow</>;
}
