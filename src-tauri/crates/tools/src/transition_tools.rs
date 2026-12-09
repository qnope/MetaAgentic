//! The tools on the transitions of a workflow, at any depth: `add_transition`, `update_transition`,
//! `delete_transition`. A transition belongs to its source state and links two siblings; a transition is
//! named by its source state and its index in the transitions of this state.
//!
//! A condition is empty or of the form `function(arguments) op value`, as the workflow server proves it: a
//! call of a tool, a comparison `==`, `!=`, `<`, `<=`, `>` or `>=`, and a value. The arguments and the value
//! are Python literals: texts, integers, floats, `True`, `False` or `None`. The text is read as Python's
//! `ast.parse` and `ast.literal_eval` read it in `mcp-servers/workflow/conditions.py`, so that each condition
//! saved here is one that the workflow server reads. The function is a public function of the tools file of
//! the workflow (see python_tools.rs), the tools that the workflow server knows.

use model::{State, StateKind, Store, Transition, Workflow};
use serde::Deserialize;

use crate::layout::place_initial;
use crate::levels::{self, INITIAL_FIXED, NO_STATE};
use crate::python_tools::python_tool_names;
use crate::workflow_tools::{load_workflow, save};
use crate::{ToolResult, to_json};

const ONE_TRANSITION: &str = "The Initial step has exactly one transition.";
const NOT_A_TARGET: &str = "The Initial step cannot be a target.";
const FINAL_NO_OUTGOING: &str = "A final state has no outgoing transition.";
const EVENT_REQUIRED: &str = "The event is required.";
const SAME_PARENT: &str = "A transition links two states of the same parent.";
const NO_TRANSITION: &str = "This transition does not exist.";

/// The fields that `update_transition` changes; a missing one keeps its value.
#[derive(Debug, Clone, Default, PartialEq, Deserialize)]
#[serde(default)]
pub struct TransitionChanges {
    pub event: Option<String>,
    pub target: Option<String>,
    pub cond: Option<String>,
}

/// A new transition from `state_id` to a sibling; returns the source state.
pub fn add_transition(
    store: &Store,
    workspace_id: &str,
    workflow_id: &str,
    state_id: &str,
    event: &str,
    target: &str,
    cond: &str,
) -> ToolResult {
    let workflow = load_workflow(store, workspace_id, workflow_id)?;
    let source = levels::find(&workflow.states, state_id).ok_or(NO_STATE)?;
    match source.kind {
        StateKind::Initial => return Err(ONE_TRANSITION.to_string()),
        StateKind::Final => return Err(FINAL_NO_OUTGOING.to_string()),
        _ => {}
    }
    let event = free_event(source, event, None)?;
    check_target(&workflow, state_id, target)?;
    let transition = Transition {
        event: event.to_string(),
        target: target.to_string(),
        cond: checked_condition(store, workspace_id, workflow_id, cond)?,
    };
    change_source(store, workspace_id, workflow, state_id, |source| {
        source.transitions.push(transition)
    })
}

/// The transition `index` of `state_id` with the changes given; the transition of an Initial step only
/// changes its target, the first step of its level, and the Initial step moves left of it. Returns the source
/// state.
pub fn update_transition(
    store: &Store,
    workspace_id: &str,
    workflow_id: &str,
    state_id: &str,
    index: usize,
    changes: &TransitionChanges,
) -> ToolResult {
    let workflow = load_workflow(store, workspace_id, workflow_id)?;
    let source = levels::find(&workflow.states, state_id).ok_or(NO_STATE)?;
    let current = source.transitions.get(index).ok_or(NO_TRANSITION)?;
    let from_initial = source.kind == StateKind::Initial;
    if from_initial && (changes.event.is_some() || changes.cond.is_some()) {
        return Err(INITIAL_FIXED.to_string());
    }
    let event = match &changes.event {
        Some(event) => free_event(source, event, Some(index))?.to_string(),
        None => current.event.clone(),
    };
    let target = changes.target.as_deref().unwrap_or(&current.target);
    check_target(&workflow, state_id, target)?;
    let cond = match &changes.cond {
        Some(cond) => checked_condition(store, workspace_id, workflow_id, cond)?,
        None => current.cond.clone(),
    };
    let transition = Transition {
        event,
        target: target.to_string(),
        cond,
    };
    let mut workflow = workflow;
    levels::find_mut(&mut workflow.states, state_id)
        .ok_or(NO_STATE)?
        .transitions[index] = transition;
    if from_initial {
        let parent = levels::parent_of(&workflow.states, state_id).ok_or(NO_STATE)?;
        let level = levels::level_mut(&mut workflow, parent.as_deref()).ok_or(NO_STATE)?;
        place_initial(level, parent.is_none());
    }
    save_source(store, workspace_id, workflow, state_id)
}

/// The transition `index` of `state_id` removed; returns the source state.
pub fn delete_transition(
    store: &Store,
    workspace_id: &str,
    workflow_id: &str,
    state_id: &str,
    index: usize,
) -> ToolResult {
    let workflow = load_workflow(store, workspace_id, workflow_id)?;
    let source = levels::find(&workflow.states, state_id).ok_or(NO_STATE)?;
    if source.kind == StateKind::Initial {
        return Err(ONE_TRANSITION.to_string());
    }
    if index >= source.transitions.len() {
        return Err(NO_TRANSITION.to_string());
    }
    change_source(store, workspace_id, workflow, state_id, |source| {
        source.transitions.remove(index);
    })
}

/// The event, trimmed, when no other transition of `source` than `changed` has it.
fn free_event<'event>(
    source: &State,
    event: &'event str,
    changed: Option<usize>,
) -> Result<&'event str, String> {
    let event = event.trim();
    if event.is_empty() {
        return Err(EVENT_REQUIRED.to_string());
    }
    let used = source
        .transitions
        .iter()
        .enumerate()
        .any(|(index, other)| Some(index) != changed && other.event == event);
    if used {
        return Err(format!(
            r#"The state "{}" already has a transition "{event}"."#,
            source.name
        ));
    }
    Ok(event)
}

/// Checks that `target` is a sibling of `source_id` other than the Initial step.
fn check_target(workflow: &Workflow, source_id: &str, target: &str) -> Result<(), String> {
    let target_state = levels::find(&workflow.states, target).ok_or(NO_STATE)?;
    if levels::parent_of(&workflow.states, target) != levels::parent_of(&workflow.states, source_id)
    {
        return Err(SAME_PARENT.to_string());
    }
    if target_state.kind == StateKind::Initial {
        return Err(NOT_A_TARGET.to_string());
    }
    Ok(())
}

/// Applies `change` to the state `state_id`, saves the workflow and returns this state.
fn change_source(
    store: &Store,
    workspace_id: &str,
    mut workflow: Workflow,
    state_id: &str,
    change: impl FnOnce(&mut State),
) -> ToolResult {
    change(levels::find_mut(&mut workflow.states, state_id).ok_or(NO_STATE)?);
    save_source(store, workspace_id, workflow, state_id)
}

/// Saves the workflow and returns the state `state_id` as saved.
fn save_source(
    store: &Store,
    workspace_id: &str,
    workflow: Workflow,
    state_id: &str,
) -> ToolResult {
    let changed = to_json(levels::find(&workflow.states, state_id).ok_or(NO_STATE)?)?;
    save(store, workspace_id, workflow)?;
    Ok(changed)
}

/// The condition, trimmed, when it is empty or of the form `function(arguments) op value` with a function
/// of the tools file of the workflow.
fn checked_condition(
    store: &Store,
    workspace_id: &str,
    workflow_id: &str,
    cond: &str,
) -> Result<String, String> {
    let cond = cond.trim();
    if !cond.is_empty() {
        let functions = python_tool_names(store, workspace_id, workflow_id)?;
        parse_condition(cond, Some(&functions))?;
    }
    Ok(cond.to_string())
}

pub const CONDITION_FORM: &str = "function(arguments) op value";
pub const CALL_FORM: &str = "function(arguments)";

/// The kind of a Python literal of a condition.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Literal {
    Text,
    Number,
    Bool,
    None,
}

/// A call `function(arguments)` of a tool of the workflow.
#[derive(Debug, Clone, PartialEq)]
pub struct Call {
    pub function: String,
    pub args: Vec<Literal>,
}

/// A condition `function(arguments) op value`.
#[derive(Debug, Clone, PartialEq)]
pub struct Condition {
    pub call: Call,
    /// One of `==`, `!=`, `<`, `<=`, `>`, `>=`.
    pub op: &'static str,
    pub value: Literal,
}

/// The call of `text`, of the form `function(arguments)`, or an error that shows this form. `functions`, when
/// given, are the names of the known tools: a call of another function is an error too.
pub fn parse_call(text: &str, functions: Option<&[String]>) -> Result<Call, String> {
    let mut parser = Parser::new(text, CALL_FORM, functions);
    let node = parser.whole()?;
    parser.call_of(node)
}

/// The condition of `text`, of the form `function(arguments) op value`, or an error that shows this form.
/// `functions`, when given, are the names of the known tools: a call of another function is an error too.
pub fn parse_condition(text: &str, functions: Option<&[String]>) -> Result<Condition, String> {
    let mut parser = Parser::new(text, CONDITION_FORM, functions);
    match parser.whole()? {
        Node::Compare(left, op, right) => Ok(Condition {
            call: parser.call_of(*left)?,
            op,
            value: parser.literal_of(*right)?,
        }),
        _ => Err(parser.wrong(NOT_ONE_COMPARISON)),
    }
}

const NOT_ONE_COMPARISON: &str = "it is not one comparison of a call with a value";
const NOT_A_CALL: &str = "it does not start with a call of a function by its name";
const NOT_A_LITERAL: &str = "an argument or the value is not a text, a number, True, False or None";
const NO_CLOSING_QUOTE: &str = "a text has no closing quote";

/// The operators, the two-character ones first.
const OPERATORS: [&str; 6] = ["==", "!=", "<=", ">=", "<", ">"];

/// The Python keywords that cannot name a function.
const KEYWORDS: [&str; 35] = [
    "False", "None", "True", "and", "as", "assert", "async", "await", "break", "class", "continue",
    "def", "del", "elif", "else", "except", "finally", "for", "from", "global", "if", "import",
    "in", "is", "lambda", "nonlocal", "not", "or", "pass", "raise", "return", "try", "while",
    "with", "yield",
];

/// The most parentheses open at once; Python allows 200.
const MAX_NESTING: usize = 100;

/// An expression of the small part of Python that a condition may use, as `ast.parse` reads it.
enum Node {
    Name(String),
    Call { callee: Box<Node>, args: Vec<Node> },
    Constant(Literal),
    Signed(Box<Node>),
    Compare(Box<Node>, &'static str, Box<Node>),
}

/// A strict reader of a condition: it never runs anything. It reads the text as `ast.parse(text, mode="eval")`
/// does and refuses each form that Python refuses; it refuses, too, a few forms that Python reads but that are
/// never needed here: names that are not ASCII, `\N{...}` escapes, escapes that Python warns about, more than
/// 100 parentheses open at once, spaces before the expression or on a last line, and the decimal integers of
/// more than 4300 digits, `_` not counted: Python refuses each of them, except those written with `0` only.
struct Parser<'text> {
    text: &'text str,
    chars: Vec<char>,
    at: usize,
    /// The parentheses open at `at`: a line break inside them is a space.
    depth: usize,
    form: &'static str,
    /// The names of the known tools, when they are checked.
    functions: Option<&'text [String]>,
}

impl<'text> Parser<'text> {
    fn new(text: &'text str, form: &'static str, functions: Option<&'text [String]>) -> Self {
        Self {
            text,
            chars: text.chars().collect(),
            at: 0,
            depth: 0,
            form,
            functions,
        }
    }

    fn wrong(&self, reason: &str) -> String {
        format!(
            r#""{}" is not of the form {}: {reason}."#,
            self.text, self.form
        )
    }

    fn peek(&self) -> Option<char> {
        self.peek_at(0)
    }

    fn peek_at(&self, offset: usize) -> Option<char> {
        self.chars.get(self.at + offset).copied()
    }

    /// The length of the line break at `offset`: `\r\n`, `\n`, `\r`, or 0 for none.
    fn line_break_at(&self, offset: usize) -> usize {
        match (self.peek_at(offset), self.peek_at(offset + 1)) {
            (Some('\r'), Some('\n')) => 2,
            (Some('\n' | '\r'), _) => 1,
            _ => 0,
        }
    }

    fn skip_spaces(&mut self) {
        while matches!(self.peek(), Some(' ' | '\t' | '\x0c')) {
            self.at += 1;
        }
    }

    fn skip_comment(&mut self) {
        while self.peek().is_some() && self.line_break_at(0) == 0 {
            self.at += 1;
        }
    }

    /// Skips the spaces, the comments, the `\` continuations, and the line breaks inside parentheses.
    fn blank(&mut self) -> Result<(), String> {
        loop {
            self.skip_spaces();
            match self.peek() {
                Some('#') => self.skip_comment(),
                Some('\\') if self.line_break_at(1) > 0 => {
                    self.at += 1 + self.line_break_at(1);
                    if self.peek().is_none() {
                        return Err(self.wrong("it ends with a \\ continuation"));
                    }
                }
                Some('\n' | '\r') if self.depth > 0 => self.at += self.line_break_at(0),
                _ => return Ok(()),
            }
        }
    }

    /// The expression of the whole text, with blank and comment lines before and after it.
    fn whole(&mut self) -> Result<Node, String> {
        if self.chars.contains(&'\0') {
            return Err(self.wrong("it holds a null character"));
        }
        self.leading_lines()?;
        let node = self.comparison()?;
        self.end()?;
        Ok(node)
    }

    fn leading_lines(&mut self) -> Result<(), String> {
        loop {
            let line_start = self.at;
            self.skip_spaces();
            if self.peek() == Some('#') {
                self.skip_comment();
            }
            match self.line_break_at(0) {
                0 if self.peek().is_some() && self.at != line_start => {
                    return Err(self.wrong("it starts with spaces"));
                }
                0 => return Ok(()),
                length => self.at += length,
            }
        }
    }

    fn end(&mut self) -> Result<(), String> {
        const MORE_TEXT: &str = "there is more text after it";
        self.blank()?;
        loop {
            match self.line_break_at(0) {
                0 if self.peek().is_some() => return Err(self.wrong(MORE_TEXT)),
                0 => return Ok(()),
                length => self.at += length,
            }
            let line_start = self.at;
            self.skip_spaces();
            match self.peek() {
                Some('#') => self.skip_comment(),
                None if self.at != line_start => {
                    return Err(self.wrong("its last line holds only spaces"));
                }
                None | Some('\n' | '\r') => {}
                Some(_) => return Err(self.wrong(MORE_TEXT)),
            }
        }
    }

    /// The call of `node`, of a function by its name with literals as arguments.
    fn call_of(&self, node: Node) -> Result<Call, String> {
        let Node::Call { callee, args } = node else {
            return Err(self.wrong(NOT_A_CALL));
        };
        let Node::Name(function) = *callee else {
            return Err(self.wrong(NOT_A_CALL));
        };
        if self
            .functions
            .is_some_and(|functions| !functions.contains(&function))
        {
            return Err(self.wrong(&format!(
                r#""{function}" is not a public function of the tools file of the workflow"#
            )));
        }
        let args = args
            .into_iter()
            .map(|arg| self.literal_of(arg))
            .collect::<Result<_, _>>()?;
        Ok(Call { function, args })
    }

    /// The literal of `node`, as `ast.literal_eval` reads it: a constant, or a number with one sign.
    fn literal_of(&self, node: Node) -> Result<Literal, String> {
        match node {
            Node::Constant(literal) => Ok(literal),
            Node::Signed(operand) if matches!(*operand, Node::Constant(Literal::Number)) => {
                Ok(Literal::Number)
            }
            _ => Err(self.wrong(NOT_A_LITERAL)),
        }
    }

    fn comparison(&mut self) -> Result<Node, String> {
        let left = self.unary()?;
        self.blank()?;
        let Some(op) = self.operator() else {
            return Ok(left);
        };
        let right = self.unary()?;
        self.blank()?;
        if self.operator().is_some() {
            return Err(self.wrong(NOT_ONE_COMPARISON));
        }
        Ok(Node::Compare(Box::new(left), op, Box::new(right)))
    }

    fn operator(&mut self) -> Option<&'static str> {
        let op = OPERATORS.into_iter().find(|op| {
            op.chars()
                .enumerate()
                .all(|(offset, c)| self.peek_at(offset) == Some(c))
        })?;
        self.at += op.len();
        Some(op)
    }

    fn unary(&mut self) -> Result<Node, String> {
        self.blank()?;
        if !matches!(self.peek(), Some('-' | '+')) {
            return self.primary();
        }
        self.at += 1;
        self.blank()?;
        if matches!(self.peek(), Some('-' | '+')) {
            return Err(self.wrong(NOT_A_LITERAL));
        }
        Ok(Node::Signed(Box::new(self.primary()?)))
    }

    /// An atom and the calls that follow it.
    fn primary(&mut self) -> Result<Node, String> {
        let mut node = self.atom()?;
        loop {
            self.blank()?;
            if self.peek() != Some('(') {
                return Ok(node);
            }
            let args = self.arguments()?;
            node = Node::Call {
                callee: Box::new(node),
                args,
            };
        }
    }

    fn atom(&mut self) -> Result<Node, String> {
        self.blank()?;
        let Some(c) = self.peek() else {
            return Err(self.wrong("it ends too early"));
        };
        match c {
            '(' => self.parenthesized(),
            '\'' | '"' => self.texts(),
            '.' if self.peek_at(1).is_some_and(|next| next.is_ascii_digit()) => self.number(),
            c if c.is_ascii_digit() => self.number(),
            c if c.is_ascii_alphabetic() || c == '_' => {
                let start = self.at;
                let word = self.word();
                if matches!(self.peek(), Some('\'' | '"')) {
                    self.at = start;
                    return self.texts();
                }
                match word.as_str() {
                    "True" | "False" => Ok(Node::Constant(Literal::Bool)),
                    "None" => Ok(Node::Constant(Literal::None)),
                    keyword if KEYWORDS.contains(&keyword) => {
                        Err(self.wrong(&format!("{keyword} is a Python keyword")))
                    }
                    _ => Ok(Node::Name(word)),
                }
            }
            other => Err(self.wrong(&format!("{other:?} is not expected here"))),
        }
    }

    fn word(&mut self) -> String {
        let start = self.at;
        while self
            .peek()
            .is_some_and(|c| c.is_ascii_alphanumeric() || c == '_')
        {
            self.at += 1;
        }
        self.chars[start..self.at].iter().collect()
    }

    fn open(&mut self) -> Result<(), String> {
        self.at += 1;
        self.depth += 1;
        if self.depth > MAX_NESTING {
            return Err(self.wrong("too many parentheses are open"));
        }
        Ok(())
    }

    /// Closes the parenthesis open if `)` is next.
    fn close(&mut self) -> Result<bool, String> {
        self.blank()?;
        let closed = self.peek() == Some(')');
        if closed {
            self.at += 1;
            self.depth -= 1;
        }
        Ok(closed)
    }

    /// An expression in parentheses; `()` and `(a,)` are tuples, not literals.
    fn parenthesized(&mut self) -> Result<Node, String> {
        self.open()?;
        if self.close()? {
            return Err(self.wrong(NOT_A_LITERAL));
        }
        let inner = self.comparison()?;
        if !self.close()? {
            return Err(self.wrong(NOT_A_LITERAL));
        }
        Ok(inner)
    }

    /// The arguments of a call: expressions separated by commas, a comma after the last one allowed.
    fn arguments(&mut self) -> Result<Vec<Node>, String> {
        self.open()?;
        let mut args = Vec::new();
        while !self.close()? {
            args.push(self.comparison()?);
            if self.close()? {
                break;
            }
            if self.peek() != Some(',') {
                return Err(self.wrong("the arguments are not literals separated by commas"));
            }
            self.at += 1;
        }
        Ok(args)
    }

    /// One text or more, side by side: Python joins them.
    fn texts(&mut self) -> Result<Node, String> {
        loop {
            self.text()?;
            self.blank()?;
            if !self.text_ahead() {
                return Ok(Node::Constant(Literal::Text));
            }
        }
    }

    /// Whether a text, with or without a prefix, starts at `at`.
    fn text_ahead(&self) -> bool {
        let prefix = self.chars[self.at..]
            .iter()
            .take_while(|c| c.is_ascii_alphanumeric() || **c == '_')
            .count();
        matches!(self.peek_at(prefix), Some('\'' | '"'))
    }

    /// One text: an optional prefix `r` or `u`, then quotes, single or triple.
    fn text(&mut self) -> Result<(), String> {
        let prefix = self.word();
        let raw = match prefix.as_str() {
            "" | "u" | "U" => false,
            "r" | "R" => true,
            _ => {
                return Err(self.wrong(&format!(
                    "a text has the prefix {prefix}: only r and u are allowed"
                )));
            }
        };
        let quote = self.peek().ok_or_else(|| self.wrong(NO_CLOSING_QUOTE))?;
        let triple = self.peek_at(1) == Some(quote) && self.peek_at(2) == Some(quote);
        self.at += if triple { 3 } else { 1 };
        loop {
            let c = self.peek().ok_or_else(|| self.wrong(NO_CLOSING_QUOTE))?;
            self.at += 1;
            match c {
                c if c == quote && !triple => return Ok(()),
                c if c == quote && self.peek() == Some(quote) && self.peek_at(1) == Some(quote) => {
                    self.at += 2;
                    return Ok(());
                }
                '\n' | '\r' if !triple => {
                    return Err(self.wrong("a text in single quotes holds a line break"));
                }
                '\\' => self.escape(raw)?,
                _ => {}
            }
        }
    }

    /// The escape after a `\` in a text: a raw text keeps it as it is.
    fn escape(&mut self, raw: bool) -> Result<(), String> {
        let escaped = self.peek().ok_or_else(|| self.wrong(NO_CLOSING_QUOTE))?;
        let line_break = self.line_break_at(0);
        if line_break > 0 {
            self.at += line_break;
            return Ok(());
        }
        self.at += 1;
        if raw {
            return Ok(());
        }
        match escaped {
            '\\' | '\'' | '"' | 'a' | 'b' | 'f' | 'n' | 'r' | 't' | 'v' => Ok(()),
            '0'..='7' => self.octal_escape(escaped),
            'x' => self.hexadecimal_escape(2, 0xFF),
            'u' => self.hexadecimal_escape(4, 0xFFFF),
            'U' => self.hexadecimal_escape(8, 0x10_FFFF),
            'N' => {
                Err(self.wrong(r"a text has a \N{...} escape: write the character or a \u escape"))
            }
            other => Err(self.wrong(&format!(
                r"a text has the unknown escape \{other}: write \\{other}"
            ))),
        }
    }

    /// One to three octal digits, up to `\377`; Python warns above it.
    fn octal_escape(&mut self, first: char) -> Result<(), String> {
        let mut value = first.to_digit(8).unwrap_or_default();
        for _ in 0..2 {
            match self.peek().and_then(|c| c.to_digit(8)) {
                Some(digit) => {
                    value = value * 8 + digit;
                    self.at += 1;
                }
                None => break,
            }
        }
        if value > 0o377 {
            return Err(self.wrong(r"a text has an octal escape above \377"));
        }
        Ok(())
    }

    /// Exactly `digits` hexadecimal digits, of a value up to `max`.
    fn hexadecimal_escape(&mut self, digits: usize, max: u32) -> Result<(), String> {
        let hex: String = self.chars.iter().skip(self.at).take(digits).collect();
        self.at += digits;
        let value = (hex.len() == digits && hex.chars().all(|c| c.is_ascii_hexdigit()))
            .then(|| u32::from_str_radix(&hex, 16).ok())
            .flatten();
        match value {
            Some(value) if value <= max => Ok(()),
            _ => Err(self.wrong(r"a text has a wrong \x, \u or \U escape")),
        }
    }

    /// An integer or a float, as the Python tokenizer reads it.
    fn number(&mut self) -> Result<Node, String> {
        let start = self.at;
        let based = self.peek() == Some('0')
            && matches!(self.peek_at(1), Some('x' | 'X' | 'o' | 'O' | 'b' | 'B'));
        while let Some(c) = self.peek() {
            let exponent_sign =
                !based && matches!(c, '+' | '-') && matches!(self.chars[self.at - 1], 'e' | 'E');
            if !(c.is_ascii_alphanumeric() || matches!(c, '_' | '.') || exponent_sign) {
                break;
            }
            self.at += 1;
        }
        let written: String = self.chars[start..self.at].iter().collect();
        if !is_python_number(&written) {
            return Err(self.wrong(&format!("{written} is not a number")));
        }
        Ok(Node::Constant(Literal::Number))
    }
}

/// Python's limit on the digits of a decimal integer literal, `_` not counted.
const MAX_DECIMAL_INTEGER_DIGITS: usize = 4300;

/// Whether `written` is a Python float, an integer of base 2, 8 or 16 of any size, or a decimal integer of at
/// most 4300 digits; `j` numbers are not.
fn is_python_number(written: &str) -> bool {
    let based = [
        (["0x", "0X"], u8::is_ascii_hexdigit as fn(&u8) -> bool),
        (["0o", "0O"], |c: &u8| (b'0'..=b'7').contains(c)),
        (["0b", "0B"], |c: &u8| matches!(c, b'0' | b'1')),
    ];
    for (prefixes, is_digit) in based {
        if let Some(digits) = prefixes
            .iter()
            .find_map(|prefix| written.strip_prefix(prefix))
        {
            return grouped(digits.strip_prefix('_').unwrap_or(digits), is_digit);
        }
    }
    let decimal = |part: &str| grouped(part, u8::is_ascii_digit);
    let (mantissa, exponent) = match written.split_once(['e', 'E']) {
        Some((mantissa, exponent)) => (mantissa, Some(exponent)),
        None => (written, None),
    };
    if let Some(exponent) = exponent
        && !decimal(exponent.strip_prefix(['+', '-']).unwrap_or(exponent))
    {
        return false;
    }
    match mantissa.split_once('.') {
        Some((whole, fraction)) => {
            !(whole.is_empty() && fraction.is_empty())
                && (whole.is_empty() || decimal(whole))
                && (fraction.is_empty() || decimal(fraction))
        }
        // An integer has no leading zero, but `00` and floats such as `07e1` do.
        None if exponent.is_some() => decimal(mantissa),
        None => {
            decimal(mantissa)
                && (!mantissa.starts_with('0') || mantissa.chars().all(|c| matches!(c, '0' | '_')))
                && mantissa.chars().filter(char::is_ascii_digit).count()
                    <= MAX_DECIMAL_INTEGER_DIGITS
        }
    }
}

/// Whether `part` is digits with single `_` between them.
fn grouped(part: &str, is_digit: fn(&u8) -> bool) -> bool {
    part.split('_')
        .all(|group| !group.is_empty() && group.bytes().all(|c| is_digit(&c)))
}
