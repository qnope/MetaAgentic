# CMake

Rules of the skill `build-system` for a project built with CMake.

## Commands
- Windows chooses the build type when it builds, and `ctest` runs no test without it. So the build command has `--config Debug` and the test command has `-C Debug`.
- `Debug` keeps the `assert` of the tests: never make `Release` the default build type.

## No global variable: always a target
Never write `set(CMAKE_<NAME> ...)`, and never call a command that acts on every target. Give each setting to the target that needs it. One exception: `set(CMAKE_AUTOMOC ON)`, `set(CMAKE_AUTOUIC ON)` and `set(CMAKE_AUTORCC ON)` are allowed. They stay as they are: never move them to a target property.

| Never | Always |
|---|---|
| `set(CMAKE_CXX_STANDARD 17)`, the option `-std=c++17` | `target_compile_features(<target> PUBLIC cxx_std_17)` |
| `set(CMAKE_CXX_FLAGS ...)`, `add_compile_options(...)` | a target that holds the options: see "Compiler options" |
| `include_directories(...)` | `target_include_directories(<target> PUBLIC ...)` |
| `add_definitions(...)`, `add_compile_definitions(...)` | `target_compile_definitions(<target> PRIVATE ...)` |
| `link_libraries(...)`, `link_directories(...)` | `target_link_libraries(<target> PRIVATE <library>)` |
| `set(CMAKE_CXX_COMPILER ...)`, `set(CMAKE_BUILD_TYPE ...)` | nothing: the person who builds chooses them on the command line |
| another `set(CMAKE_<NAME> ...)` | the property `<NAME>` of the target: `set_target_properties(<target> PROPERTIES <NAME> ...)` |

- `PUBLIC`: the targets that link this target get the setting too (the include folder and the version of the language of a library). `PRIVATE`: this target only.
- A target that links a library gets the `PUBLIC` settings of the library: do not write them again.
- A `CMAKE_` variable that no target property replaces (`CMAKE_MODULE_PATH`) stays. Name it in the report.
- The version of the language is always declared on a target, in a new `CMakeLists.txt` too. When the project names no version: C++17 (`cxx_std_17`), or C11 (`c_std_11`). Name this choice in the report.

## Compiler options: a target holds them
Compiler options that more than one target needs are written once, on an `INTERFACE` library. Each target that needs them links this library:

```
add_library(<project>_options INTERFACE)
add_library(<project>::options ALIAS <project>_options)
if(MSVC)
  target_compile_options(<project>_options INTERFACE /W4)
else()
  target_compile_options(<project>_options INTERFACE -Wall -Wextra)
endif()

target_link_libraries(<target> PRIVATE <project>::options)
```

- A compiler option goes only to the compilers that know it. The existing options stay.
- Options that only one target needs: `target_compile_options(<target> PRIVATE ...)`.

## Namespace: each library has an alias
- Each library of the project gets an alias with the namespace of the project: `add_library(<project>::<library> ALIAS <library>)`. The target keeps its name.
- `target_link_libraries` names a library by its name with `::` (`<project>::<library>`, `Qt6::Core`), never by its plain name. CMake refuses a name with `::` that is no target. A plain name that is no target becomes a linker option, without an error.
