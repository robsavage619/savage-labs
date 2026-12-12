"use client";

import { useEffect } from "react";
import { loadStride, useStrideLocal } from "./store";

/** Stored page state (sample data plus local work). Loads once; every write updates it in place. */
export function useToday() {
  const ui = useStrideLocal();
  useEffect(() => {
    void loadStride();
  }, []);
  return { ui, local: ui.server?.local ?? null, q: { isError: ui.loadError && !ui.server }, state: ui.server?.state, meta: ui.server };
}
