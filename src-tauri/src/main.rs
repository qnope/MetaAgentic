//! Entry point of the MetaAgentic desktop app.

// No console window next to the app in release builds on Windows.
#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

fn main() {
    metaagentic_lib::run();
}
