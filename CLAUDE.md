# MetaAgentic

MetaAgentic is a desktop app for developers to create agentic workflows (skills, agents, hooks, chains of steps) by chatting and with a visual editor, then run and monitor them on their projects. It runs its own agent loop and works with any LLM provider, so it does not depend on Claude Code, Cursor or any other tool.

## Technology
1. Tauri 2 desktop app
2. Rust backend (agent loop, workflow files, processes)
3. genai crate for one client to every LLM provider (Anthropic, OpenAI, Gemini, Ollama...)
4. TypeScript + React frontend
5. pnpm + Vite
6. Vitest + React Testing Library for the frontend tests
7. cargo test for the Rust tests

## How to build
- Install the dependencies: `pnpm install`
- Run the app in development: `pnpm tauri dev`
- Build the app: `pnpm tauri build`
- Run the frontend tests: `pnpm vitest run`
- Run the Rust tests: `cargo test --manifest-path src-tauri/Cargo.toml`

## Rules
- Write every feature test first with the tdd-loop workflow
- Keep the UI the same as the approved prototype in `prototype/`
- Never commit secrets or API keys
