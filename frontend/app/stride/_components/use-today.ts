"use client";

import { useStrideToday } from "@/lib/stride-api";
import { overridesOf, useStrideLocal } from "./store";

/** Today state with the client's local overrides applied by the (pure) sample endpoint. */
export function useToday() {
  const local = useStrideLocal();
  const q = useStrideToday(overridesOf(local));
  return { local, q, state: q.data?.state, meta: q.data };
}
