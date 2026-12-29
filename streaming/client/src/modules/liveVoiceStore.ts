import { create } from "zustand";

export type LiveVoicePhase = "off" | "connecting" | "on";

type LiveVoiceState = {
  phase: LiveVoicePhase;
  toggles: number;
  setPhase: (phase: LiveVoicePhase) => void;
  toggle: () => void;
};

export const useLiveVoiceStore = create<LiveVoiceState>((set) => ({
  phase: "off",
  toggles: 0,
  setPhase: (phase) => set({ phase }),
  toggle: () => set((state) => ({ toggles: state.toggles + 1 })),
}));
