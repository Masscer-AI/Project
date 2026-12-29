import { STREAMING_BACKEND_URL } from "./constants";

const INPUT_RATE = 16000;
const FRAME_SAMPLES = 640;
const PLAY_AHEAD_SECONDS = 0.05;
const LOUD = 100;
const ICE_WAIT_MS = 3000;
const LEVEL_CHECK_MS = 120;
const LEVEL_HOLD_MS = 400;
const LEVEL_LOUD = 4;

const CAPTURE_WORKLET = `
class LiveCapture extends AudioWorkletProcessor {
  constructor() {
    super();
    this.ratio = sampleRate / ${INPUT_RATE};
    this.position = 0;
    this.sum = 0;
    this.count = 0;
    this.frame = new Int16Array(${FRAME_SAMPLES});
    this.filled = 0;
  }
  process(inputs) {
    const input = inputs[0][0];
    if (!input) return true;
    for (let i = 0; i < input.length; i++) {
      this.sum += input[i];
      this.count += 1;
      this.position += 1;
      if (this.position < this.ratio) continue;
      this.position -= this.ratio;
      const sample = Math.max(-1, Math.min(1, this.sum / this.count));
      this.sum = 0;
      this.count = 0;
      this.frame[this.filled++] = sample * 32767;
      if (this.filled === this.frame.length) {
        this.port.postMessage(this.frame.buffer, [this.frame.buffer]);
        this.frame = new Int16Array(${FRAME_SAMPLES});
        this.filled = 0;
      }
    }
    return true;
  }
}
registerProcessor("live-capture", LiveCapture);
`;

export type LiveVoiceTaskStatus =
  | "queued"
  | "started"
  | "finished"
  | "failed"
  | "stopped";

export type LiveVoiceEvent =
  | { type: "ready"; sample_rate: number; video?: boolean }
  | { type: "offer_needed" }
  | { type: "answer"; sdp: string }
  | { type: "line"; id: number; speaker: "person" | "agent"; text: string }
  | { type: "busy"; busy: boolean }
  | {
      type: "task";
      id: number;
      agent_slug: string;
      agent_name: string;
      text: string;
      conversation_id: string | null;
      status: LiveVoiceTaskStatus;
    }
  | { type: "interrupted" }
  | { type: "error"; code: string; billing_reason: string | null }
  | { type: "ended"; reason: string; failed: boolean };

export type LiveVoiceStart = {
  token: string;
  timezone: string;
  locale: string;
};

export type LiveVideoSource = "camera" | "screen";

type LiveVoiceHandlers = {
  onEvent: (event: LiveVoiceEvent) => void;
  onSpeaking: (speaking: boolean) => void;
  onVideo: (stream: MediaStream | null, source: LiveVideoSource | null) => void;
  onClosed: () => void;
};

export class LiveVoiceConnection {
  private sources = new Set<AudioBufferSourceNode>();
  private playAt = 0;
  private sampleRate = INPUT_RATE;
  private ready = false;
  private closed = false;
  private speakingTimer: ReturnType<typeof setTimeout> | null = null;
  private peer: RTCPeerConnection | null = null;
  private videoSender: RTCRtpSender | null = null;
  private videoTrack: MediaStreamTrack | null = null;
  private remoteAudio: HTMLAudioElement | null = null;
  private levelTimer: ReturnType<typeof setInterval> | null = null;

  private constructor(
    private stream: MediaStream,
    private context: AudioContext,
    private socket: WebSocket,
    private handlers: LiveVoiceHandlers
  ) {}

  static async open(
    start: LiveVoiceStart,
    handlers: LiveVoiceHandlers
  ): Promise<LiveVoiceConnection> {
    const stream = await navigator.mediaDevices.getUserMedia({
      audio: {
        channelCount: 1,
        echoCancellation: true,
        noiseSuppression: true,
        autoGainControl: true,
      },
    });
    const context = new AudioContext();
    const moduleURL = URL.createObjectURL(
      new Blob([CAPTURE_WORKLET], { type: "application/javascript" })
    );
    try {
      await context.audioWorklet.addModule(moduleURL);
    } catch (error) {
      stream.getTracks().forEach((track) => track.stop());
      void context.close();
      throw error;
    } finally {
      URL.revokeObjectURL(moduleURL);
    }
    const socket = new WebSocket(
      STREAMING_BACKEND_URL.replace(/^http/, "ws") + "/live/ws"
    );
    socket.binaryType = "arraybuffer";
    const connection = new LiveVoiceConnection(stream, context, socket, handlers);
    connection.capture();
    socket.onopen = () => socket.send(JSON.stringify({ type: "start", ...start }));
    socket.onmessage = (message) => connection.receive(message.data);
    socket.onclose = () => connection.close();
    return connection;
  }

  setMuted(muted: boolean) {
    this.stream.getAudioTracks().forEach((track) => {
      track.enabled = !muted;
    });
  }

  end() {
    if (this.socket.readyState === WebSocket.OPEN) {
      this.socket.send(JSON.stringify({ type: "end" }));
    } else {
      this.close();
    }
  }

  close() {
    if (this.closed) return;
    this.closed = true;
    if (this.speakingTimer) clearTimeout(this.speakingTimer);
    if (this.levelTimer) clearInterval(this.levelTimer);
    this.videoTrack?.stop();
    this.remoteAudio?.pause();
    this.peer?.close();
    this.stream.getTracks().forEach((track) => track.stop());
    void this.context.close();
    this.socket.close();
    this.handlers.onClosed();
  }

  async shareVideo(source: LiveVideoSource) {
    if (!this.videoSender) return;
    const media =
      source === "camera"
        ? await navigator.mediaDevices.getUserMedia({
            video: {
              facingMode: { ideal: "environment" },
              width: { ideal: 1280 },
              frameRate: { ideal: 15 },
            },
          })
        : await navigator.mediaDevices.getDisplayMedia({
            video: { frameRate: { ideal: 10 } },
          });
    const track = media.getVideoTracks()[0];
    if (this.closed || !track) {
      media.getTracks().forEach((item) => item.stop());
      return;
    }
    this.dropVideoTrack();
    this.videoTrack = track;
    track.onended = () => this.stopVideo();
    await this.videoSender.replaceTrack(track);
    this.sendControl({ type: "video", on: true });
    this.handlers.onVideo(media, source);
  }

  stopVideo() {
    if (!this.videoTrack) return;
    this.dropVideoTrack();
    void this.videoSender?.replaceTrack(null);
    this.sendControl({ type: "video", on: false });
    this.handlers.onVideo(null, null);
  }

  private dropVideoTrack() {
    if (!this.videoTrack) return;
    this.videoTrack.onended = null;
    this.videoTrack.stop();
    this.videoTrack = null;
  }

  private sendControl(message: object) {
    if (this.socket.readyState === WebSocket.OPEN) {
      this.socket.send(JSON.stringify(message));
    }
  }

  private async offer() {
    const peer = new RTCPeerConnection();
    this.peer = peer;
    this.stream.getAudioTracks().forEach((track) => peer.addTrack(track, this.stream));
    this.videoSender = peer.addTransceiver("video", { direction: "sendonly" }).sender;
    peer.createDataChannel("oai-events");
    peer.ontrack = (event) => {
      if (event.track.kind === "audio") this.playRemote(event.track);
    };
    peer.onconnectionstatechange = () => {
      if (peer.connectionState === "failed") this.close();
    };
    await peer.setLocalDescription(await peer.createOffer());
    if (peer.iceGatheringState !== "complete") {
      await new Promise<void>((resolve) => {
        const timer = setTimeout(resolve, ICE_WAIT_MS);
        peer.addEventListener("icegatheringstatechange", () => {
          if (peer.iceGatheringState === "complete") {
            clearTimeout(timer);
            resolve();
          }
        });
      });
    }
    this.sendControl({ type: "offer", sdp: peer.localDescription?.sdp ?? "" });
  }

  private playRemote(track: MediaStreamTrack) {
    const remote = new MediaStream([track]);
    const audio = new Audio();
    audio.autoplay = true;
    audio.srcObject = remote;
    void audio.play().catch(() => undefined);
    this.remoteAudio = audio;
    const analyser = this.context.createAnalyser();
    this.context.createMediaStreamSource(remote).connect(analyser);
    const samples = new Uint8Array(analyser.fftSize);
    let speaking = false;
    let loudAt = 0;
    this.levelTimer = setInterval(() => {
      analyser.getByteTimeDomainData(samples);
      let peak = 0;
      for (let i = 0; i < samples.length; i++) {
        peak = Math.max(peak, Math.abs(samples[i] - 128));
      }
      if (peak > LEVEL_LOUD) loudAt = performance.now();
      const now = performance.now() - loudAt < LEVEL_HOLD_MS;
      if (now !== speaking) {
        speaking = now;
        this.handlers.onSpeaking(speaking);
      }
    }, LEVEL_CHECK_MS);
  }

  private capture() {
    const microphone = this.context.createMediaStreamSource(this.stream);
    const capture = new AudioWorkletNode(this.context, "live-capture");
    const silence = this.context.createGain();
    silence.gain.value = 0;
    capture.port.onmessage = (message) => {
      if (this.ready && !this.peer && this.socket.readyState === WebSocket.OPEN) {
        this.socket.send(message.data);
      }
    };
    microphone.connect(capture).connect(silence).connect(this.context.destination);
  }

  private receive(data: string | ArrayBuffer) {
    if (typeof data !== "string") {
      this.play(data);
      return;
    }
    const event = JSON.parse(data) as LiveVoiceEvent;
    if (event.type === "offer_needed") {
      this.offer().catch((error) => {
        console.error("Could not start the live video call:", error);
        this.close();
      });
      return;
    }
    if (event.type === "answer") {
      this.peer
        ?.setRemoteDescription({ type: "answer", sdp: event.sdp })
        .catch((error) => {
          console.error("Could not connect the live video call:", error);
          this.close();
        });
      return;
    }
    if (event.type === "ready") {
      this.sampleRate = event.sample_rate;
      this.ready = true;
      this.handlers.onEvent({ ...event, video: this.peer !== null });
      return;
    }
    if (event.type === "interrupted" && !this.peer) {
      this.stopPlayback();
    }
    this.handlers.onEvent(event);
  }

  private play(data: ArrayBuffer) {
    const samples = new Int16Array(data);
    if (samples.length === 0 || this.closed) return;
    const buffer = this.context.createBuffer(1, samples.length, this.sampleRate);
    const channel = buffer.getChannelData(0);
    let peak = 0;
    for (let i = 0; i < samples.length; i++) {
      channel[i] = samples[i] / 32768;
      peak = Math.max(peak, Math.abs(samples[i]));
    }
    const source = this.context.createBufferSource();
    source.buffer = buffer;
    source.connect(this.context.destination);
    source.onended = () => this.sources.delete(source);
    this.sources.add(source);
    this.playAt = Math.max(
      this.context.currentTime + PLAY_AHEAD_SECONDS,
      this.playAt
    );
    source.start(this.playAt);
    this.playAt += buffer.duration;
    if (peak > LOUD) this.setSpeakingUntil(this.playAt);
  }

  private stopPlayback() {
    this.sources.forEach((source) => source.stop());
    this.sources.clear();
    this.playAt = 0;
    this.setSpeakingUntil(0);
  }

  private setSpeakingUntil(end: number) {
    if (this.speakingTimer) clearTimeout(this.speakingTimer);
    const remaining = end - this.context.currentTime;
    this.handlers.onSpeaking(remaining > 0);
    if (remaining > 0) {
      this.speakingTimer = setTimeout(
        () => this.handlers.onSpeaking(false),
        remaining * 1000
      );
    }
  }
}
