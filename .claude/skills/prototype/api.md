# HTTP API

Format of the skill `prototype` for an HTTP API.

The prototype is a Markdown file of example requests and responses. The API is not written: no server, no client, no OpenAPI file.

- One code block per case, under a title that names the case: the request, an empty line, the response.
- A request is the line `<METHOD> <path>`, then its body.
- A response is the line `<status code> <reason>`, then its body.

````
## Create a user

```
POST /users
{"name": "Ada"}

201 Created
{"id": 1, "name": "Ada"}
```
````
