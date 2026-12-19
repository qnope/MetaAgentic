// Calls the JSON API of the designer (`app.py`); an error answer raises its message.
export async function api(method, path, body) {
  const r = await fetch("/api" + path, {
    method, headers: { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const data = await r.json();
  if (!r.ok) throw new Error(data.error || r.statusText);
  return data;
}
