# Code API

Format of the skill `prototype` for a code API: the types and the functions of a class, a module or a library.

The prototype is a Markdown file of declarations and example calls, in the language of the project. The API is not written: no header and no source file.

- First the section `## Declarations`: one code block with each type and each function, with the type of each parameter and of each result, and no body.
- Then one section per case, under a title that names the case: one code block with the calls as the developer writes them.
- The result of a call is a comment on the line of the call: the value that it returns (`// 8080`), or the error that it raises (`// throws std::runtime_error`).
- Each code block names its language.

````
## Declarations

```cpp
class Config {
public:
  static Config load(const std::string& path);
  int port() const;
};
```

## Read the port

```cpp
Config config = Config::load("app.toml");
config.port();  // 8080
```
````
