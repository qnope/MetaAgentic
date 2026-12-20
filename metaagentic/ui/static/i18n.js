// Language of the designer: French (the texts written in app.js) or English.
// A text is looked up by its French wording, so the code stays readable and a text
// missing from ENGLISH simply shows in French. The choice is kept in the browser
// (shared by the designer and the run windows); the first time, the browser's language
// decides. Changing it reloads the page.
const LANGUAGE_KEY = "language";
export const LANGUAGES = { fr: "Français", en: "English" };

function initialLanguage() {
  const saved = localStorage.getItem(LANGUAGE_KEY);
  if (saved in LANGUAGES) return saved;
  return (navigator.language || "").toLowerCase().startsWith("fr") ? "fr" : "en";
}

export const language = initialLanguage();
document.documentElement.lang = language;

export function setLanguage(choice) {
  localStorage.setItem(LANGUAGE_KEY, choice);
  location.reload();
}

// `{name}` in a text is replaced by `values.name`.
const PLACEHOLDER = /\{(\w+)\}/g;

export function t(french, values = {}) {
  const text = language === "en" ? ENGLISH[french] ?? french : french;
  return text.replace(PLACEHOLDER, (placeholder, name) => (name in values ? String(values[name]) : placeholder));
}

// The "info" of a reference comes from the server (`references.py`), in French.
const HISTORY_INFO = /^liste des sorties de (.+)$/;

export function referenceInfo(info) {
  const history = HISTORY_INFO.exec(info);
  return history ? t("liste des sorties de {step}", { step: history[1] }) : t(info);
}

export const ENGLISH = {
  // Agentic nodes
  "modèle par défaut": "default model",
  "défaut": "default",
  "par défaut": "default",
  "modèle :": "model:",
  // Runs
  "en cours": "running",
  "terminé": "done",
  "terminée": "done",
  "en échec": "failed",
  "interrompu": "interrupted",
  "interrompue": "interrupted",
  "pas encore exécutée": "not run yet",
  "dossier :": "folder:",
  "workflow :": "workflow:",
  "Double-clic pour suivre en direct": "Double-click to follow it live",
  "retirer de la liste": "remove from the list",
  "En cours d'exécution": "Running",
  "Aucun workflow en cours. Lance-en un avec ▶ Exécuter ou": "No workflow running. Start one with ▶ Run or",
  "Récents": "Recent",
  "{n} exécution": "{n} run",
  "{n} exécutions": "{n} runs",
  ", {n} en parallèle": ", {n} in parallel",
  "voir le JSON complet": "see the full JSON",
  "copier le JSON": "copy the JSON",
  "copié ✓": "copied ✓",
  "copier": "copy",
  "texte": "text",
  "agrandir ⤢": "expand ⤢",
  "fermer (Échap)": "close (Escape)",
  "Chargement…": "Loading…",
  "démarré à {time}": "started at {time}",
  "{input} en entrée / {output} en sortie": "{input} in / {output} out",
  " (+{n} en cache)": " (+{n} cached)",
  "tokens : {tokens}": "tokens: {tokens}",
  "Tokens de toutes les étapes du run": "Tokens of every step of the run",
  "Total de toutes ses exécutions (sous-étapes comprises)": "Total of all its runs (inner steps included)",
  "Durée : {value}": "Duration: {value}",
  "Tokens : {value}": "Tokens: {value}",
  "Coût : {value}": "Cost: {value}",
  "voir tout le run": "see the whole run",
  "Sorties (la plus récente d'abord)": "Outputs (latest first)",
  "Pas encore de sortie.": "No output yet.",
  "Clique sur une étape pour voir ses sorties.": "Click a step to see its outputs.",
  "Entrée": "Input",
  "Résultat": "Result",
  "Journal": "Log",
  "suivre": "follow",
  // Workflow list
  "nouveau workflow": "new workflow",
  "nom, ou dossier/nom pour le créer dans un dossier": "name, or folder/name to create it in a folder",
  "nouveau workflow dans ce dossier": "new workflow in this folder",
  "supprimer": "delete",
  "Supprimer {name} ?": "Delete {name}?",
  "Choisis ou crée un workflow.": "Pick or create a workflow.",
  "Langue": "Language",
  "Éditer": "Edit",
  "Aperçu": "Preview",
  "Double-clic pour éditer": "Double-click to edit",
  "(vide)": "(empty)",
  // Chat
  "Modèle": "Model",
  "choisis d'abord un modèle": "pick a model first",
  "non supporté par ce modèle": "not supported by this model",
  "non supporté": "not supported",
  "Aucun outil utilisé": "No tool used",
  "{n} outil utilisé": "{n} tool used",
  "{n} outils utilisés": "{n} tools used",
  "{n} intégré": "{n} built-in",
  "{n} intégrés": "{n} built-in",
  "{n} en erreur": "{n} failed",
  "intégré": "built-in",
  "Vider la conversation ?": "Clear the conversation?",
  "Vider la conversation (le workflow n'est pas modifié)": "Clear the conversation (the workflow is not changed)",
  "Vider": "Clear",
  "Décris le workflow à créer ou modifier (Entrée pour envoyer)": "Describe the workflow to create or change (Enter to send)",
  "Envoyer": "Send",
  // Graph
  "glisser vers une étape pour créer une transition": "drag to a step to create a transition",
  "Glisser vers une autre étape pour changer la cible": "Drag to another step to change the target",
  "Ajoute dans la box sélectionnée, sinon au niveau de la sélection": "Adds into the selected box, else at the level of the selection",
  "+ Étape": "+ Step",
  "Supprimer": "Delete",
  "Ajuster": "Fit",
  "Graphe": "Graph",
  // Fields and references
  "texte {{ }}": "text {{ }}",
  "Texte : seules les variables entre {{ }} sont remplacées, le reste est gardé tel quel.":
    "Text: only the variables between {{ }} are replaced, the rest is kept as is.",
  "Expression évaluée : tout le champ est calculé (références sans {{ }}, comparaisons, and/or/not, len()).":
    "Evaluated expression: the whole field is computed (references without {{ }}, comparisons, and/or/not, len()).",
  "JSON invalide": "invalid JSON",
  "Texte : les variables s'écrivent": "Text: variables are written",
  "(tape": "(type",
  "ou Ctrl+Espace).": "or Ctrl+Space).",
  "Expression évaluée : variables sans": "Evaluated expression: variables without",
  ", ex.": ", e.g.",
  "(Ctrl+Espace).": "(Ctrl+Space).",
  "sortie de l'étape précédente": "output of the previous step",
  "entrée du workflow (ou de la box)": "input of the workflow (or of the box)",
  "élément de la liste traité par ce passage": "element of the list handled by this run",
  "liste des sorties de {step}": "list of the outputs of {step}",
  // JSON schema editor
  "toutes les variantes": "all the variants",
  "exactement une variante": "exactly one variant",
  "au moins une variante": "at least one variant",
  "ne doit pas valider": "must not match",
  "autre": "other",
  "de": "of",
  "supprimer le groupe {group}": "delete the group {group}",
  "supprimer la variante": "delete the variant",
  "+ Variante": "+ Variant",
  "nom": "name",
  "champ obligatoire": "required field",
  "requis": "required",
  "supprimer le champ": "delete the field",
  "description (optionnelle)": "description (optional)",
  "exige aussi": "also requires",
  "ne plus exiger ce champ": "stop requiring this field",
  "exiger un champ de l'objet englobant": "require a field of the enclosing object",
  "+ champ…": "+ field…",
  "+ Champ": "+ Field",
  "Ce schéma n'est pas un objet : édition en JSON uniquement": "This schema is not an object: JSON editing only",
  "Visuel": "Visual",
  // Step and transition settings
  "depuis": "from",
  "vers": "to",
  "Supprimer la transition": "Delete the transition",
  "Modifier les fichiers sans demander": "Edit files without asking",
  "Modifier les fichiers et lancer des commandes shell sans demander": "Edit files and run shell commands without asking",
  "Le client {name} n'a pas de permission réglable.": "The client {name} has no permission to set.",
  "Client inconnu.": "Unknown client.",
  "non supporté par ce client": "not supported by this client",
  "Sans permission, l'agent ne peut écrire aucun fichier.": "Without permission, the agent cannot write any file.",
  "sous-workflow": "sub-workflow",
  "inline (dessiné dans l'étape)": "inline (drawn inside the step)",
  "fichier JSON (path)": "JSON file (path)",
  "Chaque passage reçoit un élément de la liste comme entrée : un objet tel quel (":
    "Each run gets one element of the list as its input: an object as is (",
  "), sinon": "), else",
  "; sortie :": "; output:",
  "dans l'ordre de la liste.": "in list order.",
  "inconnu": "unknown",
  "Sélectionne une étape pour éditer ses paramètres.": "Select a step to edit its settings.",
  "{field} : entier >= 1 attendu": "{field}: integer >= 1 expected",
  "condition, ex. {step}.score >= 7": "condition, e.g. {step}.score >= 7",
  "nouveau label": "new label",
  // Running a workflow from the designer (launch.js)
  "▶ Exécuter": "▶ Run",
  "Lancer ce workflow et suivre son exécution": "Run this workflow and follow it",
  "Exécuter un workflow": "Run a workflow",
  "Workflow": "Workflow",
  "Client": "Client",
  "celui de chaque étape": "the one of each step",
  "{client} pour toutes les étapes": "{client} for every step",
  "Dossier de travail": "Working directory",
  "agents et scripts y travaillent": "agents and scripts work in it",
  "Parcourir": "Browse",
  "Aucun sous-dossier": "No subfolder",
  // Folder of workflows (folders.js)
  "Ouvrir un autre dossier de workflows": "Open another folder of workflows",
  "Ouvrir…": "Open…",
  "Ouvrir un dossier de workflows": "Open a folder of workflows",
  "Dossier": "Folder",
  "ses workflows et ceux de ses sous-dossiers": "its workflows and those of its subfolders",
  "Récents": "Recent",
  "Ouvrir": "Open",
  "vide : l'entrée sera {}": "empty: the input will be {}",
  "objet JSON": "JSON object",
  "texte : {{input}} le rendra tel quel": "text: {{input}} renders it as is",
  "{\"request\": \"...\"} ou du texte": "{\"request\": \"...\"} or text",
  "Les questions des scripts (ask_user) s'affichent dans la fenêtre de suivi du run.":
    "Questions of scripts (ask_user) show up in the window following the run.",
  "Annuler": "Cancel",
  "Démarrage…": "Starting…",
  "▶ Lancer": "▶ Start",
  "Arrêter ce run ?": "Stop this run?",
  "■ Arrêter": "■ Stop",
  "↻ Reprendre": "↻ Resume",
  "Relance le workflow dans un nouveau run : les étapes déjà passées redonnent leur sortie au lieu de s'exécuter, il reprend à l'étape qui a échoué": "Runs the workflow again in a new run: the steps already done give back their output instead of running, so it goes on from the step that failed",
  "sortie reprise du run précédent": "output taken from the resumed run",
  "Run repris par celui-ci": "Run this one resumes",
  "reprend {id}": "resumes {id}",
  "Arrête le run et les scripts ou agents qu'il exécute": "Stops the run and the scripts or agents it runs",
  "Le workflow te pose une question": "The workflow asks you a question",
  "Le workflow te pose des questions": "The workflow asks you some questions",
  "Clique une ou plusieurs réponses, ou écris la tienne. Aucune réponse n'est obligatoire.":
    "Click one or several answers, or write your own. No answer is mandatory.",
  "Autre réponse, ou précision…": "Another answer, or a detail…",
  "Envoyer et arrêter les questions": "Send and stop the questions",
  "{count} en attente": "{count} waiting",
  "Ta réponse… Ctrl/⌘+Entrée pour envoyer. Colle une capture ou dépose des fichiers ici.":
    "Your answer… Ctrl/⌘+Enter to send. Paste a screenshot or drop files here.",
  "retirer": "remove",
  "📎 Joindre des fichiers": "📎 Attach files",
  // Git worktrees (launch.js, parallel_for_each settings)
  "Worktree git": "Git worktree",
  "le dossier n'est pas dans un dépôt git": "the directory is not in a git repository",
  "pour isoler le run ou réutiliser un worktree déjà configuré": "to isolate the run or reuse a worktree already set up",
  "aucun : le dossier tel quel": "none: the directory as it is",
  "HEAD détachée": "detached HEAD",
  "principal": "main",
  "introuvable": "not found",
  "nouveau worktree…": "new worktree…",
  "nom de la nouvelle branche": "name of the new branch",
  "mon-worktree": "my-worktree",
  "aucun : tous dans le dossier du workflow": "none: all in the workflow's directory",
  "un nouveau worktree git par passage": "a new git worktree per run",
  "des worktrees existants (un par passage en cours)": "existing worktrees (one per run in progress)",
  "dossiers ou branches, séparés par des virgules": "folders or branches, separated by commas",
  "Chaque passage travaille sur sa propre branche, gardée ensuite ; sortie : aussi": "Each run works on its own branch, kept afterwards; output: also",
  "Un worktree n'est utilisé que par un passage à la fois ; sortie : aussi": "A worktree is used by one run at a time; output: also",
  "Les agents des passages parallèles modifient alors les mêmes fichiers.": "The agents of parallel runs then edit the same files.",
};
