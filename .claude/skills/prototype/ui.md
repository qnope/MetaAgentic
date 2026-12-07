# UI

Format of the skill `prototype` for a UI: a screen, a window, a page or a dialog.

The prototype is one dynamic HTML page. The human partner serves it with Python and opens it in a browser. In the report, give the command and the address:

```
python3 -m http.server 8000 --directory prototype
http://localhost:8000/<name>.html
```

- **One file.** The CSS is in one `<style>` tag and the JavaScript in one `<script>` tag of the page. No `<link>`, no other file, and nothing from the network.
- **The real size.** Draw the UI in a frame of the size of the real one, never over the whole width of the browser: a phone screen is `390px` wide.
- **It reacts like the real UI.** A click, a typed text or a choice changes the page as the final UI will, with no reload. For example, a button that checks a field shows the error of this field. The data is fake and written in the script: no request to a server.
- **Every case can be reached.** Each case of the list is reached by the actions of the user.
