// Text fields (prompts, scripts, ...) save an edit when they lose the focus. A field can also
// disappear while it still has the focus, with no blur at all: another workflow or step opened
// while typing (some browsers do not move the focus on a click). It then saves on unmount.
import { useEffect, useRef } from "react";

// Calls `save` (its latest version, so it sees the latest text) when the component unmounts.
export function useSaveOnUnmount(save) {
  const latestSave = useRef(save);
  latestSave.current = save;
  useEffect(() => () => latestSave.current(), []);
}
