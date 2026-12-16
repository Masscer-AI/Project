import { useEffect, useRef, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { useTranslation } from "react-i18next";
import { DEFAULT_ORGANIZATION_ID } from "../../modules/constants";
import { drawHouse, HOUSE_PAL } from "./houseCanvas";
import film1 from "./films/01.mp4";
import film2 from "./films/02.mp4";
import film3 from "./films/03.mp4";
import film4 from "./films/04.mp4";
import film5 from "./films/05.mp4";
import film6 from "./films/06.mp4";
import film7 from "./films/07.mp4";
import film8 from "./films/08.mp4";
import "./house.css";

const FILMS = [film1, film2, film3, film4, film5, film6, film7, film8];

type HouseScene = {
  eye: string;
  title: string;
  accent: string;
  body: string;
  hero?: boolean;
  night?: boolean;
  brigade?: boolean;
};

const SCENES: HouseScene[] = [
  { eye: "house-eye-0", title: "house-title-0", accent: "house-accent-0", body: "house-body-0", hero: true },
  { eye: "house-eye-1", title: "house-title-1", accent: "house-accent-1", body: "house-body-1" },
  { eye: "house-eye-2", title: "house-title-2", accent: "house-accent-2", body: "house-body-2" },
  { eye: "house-eye-3", title: "house-title-3", accent: "house-accent-3", body: "house-body-3" },
  { eye: "house-eye-4", title: "house-title-4", accent: "house-accent-4", body: "house-body-4" },
  { eye: "house-eye-5", title: "house-title-5", accent: "house-accent-5", body: "house-body-5", night: true },
  {
    eye: "house-eye-6",
    title: "house-title-6",
    accent: "house-accent-6",
    body: "house-body-6",
    night: true,
    brigade: true,
  },
  { eye: "house-eye-7", title: "house-title-7", accent: "house-accent-7", body: "house-body-7" },
];

const BRIGADE: [string, string][] = [
  ["Radar", "house-role-web"],
  ["Índice", "house-role-knowledge"],
  ["Lupa", "house-role-docs"],
  ["Umbral", "house-role-lists"],
  ["Miga", "house-role-examples"],
  ["Relevo", "house-role-handoff"],
  ["Compás", "house-role-tasks"],
  ["Faro", "house-role-alerts"],
  ["Croma", "house-role-image"],
  ["Corte", "house-role-video"],
  ["Eco", "house-role-voice"],
  ["Lienzo", "house-role-decks"],
  ["Tinta", "house-role-writing"],
  ["Trama", "house-role-sheets"],
  ["Bit", "house-role-text"],
  ["Sello", "house-role-permissions"],
  ["Nexo", "house-role-whatsapp"],
  ["Ritmo", "house-role-calendar"],
  ["Postal", "house-role-email"],
  ["Lobby", "house-role-webchat"],
];

function pad(n: number) {
  return String(n).padStart(2, "0");
}

export function HouseHome() {
  const { t, i18n } = useTranslation();
  const navigate = useNavigate();
  const railRef = useRef<HTMLElement>(null);
  const endRef = useRef<HTMLElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const sceneRefs = useRef<Array<HTMLElement | null>>([]);
  const videoRefs = useRef<Array<HTMLVideoElement | null>>([]);
  const activeRef = useRef(0);
  const [active, setActive] = useState(0);
  const [paused, setPaused] = useState(false);
  const [reduced, setReduced] = useState(false);
  const lang = i18n.language?.toLowerCase().startsWith("es") ? "es" : "en";

  useEffect(() => {
    const query = window.matchMedia("(prefers-reduced-motion: reduce)");
    const apply = () => {
      setReduced(query.matches);
      if (query.matches) setPaused(true);
    };
    apply();
    query.addEventListener?.("change", apply);
    return () => query.removeEventListener?.("change", apply);
  }, []);

  useEffect(() => {
    const rail = railRef.current;
    if (!rail) return;
    const sync = () => {
      const mark = rail.scrollTop + rail.clientHeight * 0.35;
      let next = 0;
      sceneRefs.current.forEach((node, index) => {
        if (node && node.offsetTop <= mark) next = index;
      });
      if (next !== activeRef.current) {
        activeRef.current = next;
        setActive(next);
      }
    };
    sync();
    rail.addEventListener("scroll", sync, { passive: true });
    return () => rail.removeEventListener("scroll", sync);
  }, []);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    let frame = 0;
    let phase = 0;
    let last = performance.now();
    const tick = (now: number) => {
      const dt = Math.min(0.06, Math.max(0, (now - last) / 1000));
      last = now;
      if (!paused && !reduced && !document.hidden) phase += dt * 0.25;
      drawHouse(canvas, activeRef.current, phase);
      frame = requestAnimationFrame(tick);
    };
    frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame);
  }, [paused, reduced]);

  useEffect(() => {
    videoRefs.current.forEach((video, index) => {
      if (!video) return;
      const play = index === active && !paused && !reduced && !document.hidden;
      if (play) {
        video.play().catch(() => undefined);
      } else {
        video.pause();
      }
    });
  }, [active, paused, reduced]);

  const start = () => {
    const signupUrl = DEFAULT_ORGANIZATION_ID
      ? `/signup?orgId=${DEFAULT_ORGANIZATION_ID}`
      : "/signup";
    navigate(signupUrl);
  };

  const scrollToScene = (index: number) => {
    const behavior = paused || reduced ? "auto" : "smooth";
    if (index >= SCENES.length) {
      endRef.current?.scrollIntoView({ behavior, block: "start" });
      return;
    }
    sceneRefs.current[index]?.scrollIntoView({ behavior, block: "start" });
  };

  const setLang = (lng: "en" | "es") => {
    void i18n.changeLanguage(lng);
    localStorage.setItem("language", lng);
  };

  const tone = HOUSE_PAL[active] ?? HOUSE_PAL[0];
  const night = active === 5 || active === 6;

  return (
    <div
      className={`house${paused ? " is-paused" : ""}${reduced ? " is-reduced" : ""}`}
      style={{
        ["--base" as string]: tone[0],
        ["--fg" as string]: night ? "#fff9ed" : "#291f2a",
        ["--v" as string]: night ? "#dfc4ff" : "#623496",
      }}
    >
      <canvas ref={canvasRef} className="house__art" aria-hidden="true" />
      <div className="house__films" aria-hidden="true">
        {FILMS.map((src, index) => (
          <video
            key={src}
            ref={(node) => {
              videoRefs.current[index] = node;
            }}
            className={active === index ? "is-on" : ""}
            src={src}
            muted
            playsInline
            loop
            preload="metadata"
          />
        ))}
      </div>
      <div className="house__veil" aria-hidden="true" />

      <header className="house__mast">
        <button type="button" className="house__brand" onClick={() => scrollToScene(0)}>
          MASSCER
        </button>
        <div className="house__tools">
          <button type="button" onClick={start}>
            {t("get-started")}
          </button>
          <Link className="house__wide" to="/login">
            {t("login")}
          </Link>
          <div className="house__lang" role="group" aria-label={t("house-language")}>
            <button type="button" aria-pressed={lang === "en"} onClick={() => setLang("en")}>
              EN
            </button>
            <button type="button" aria-pressed={lang === "es"} onClick={() => setLang("es")}>
              ES
            </button>
          </div>
        </div>
      </header>

      <main ref={railRef} className="house__rail" tabIndex={0} aria-label={t("house-main")}>
        {SCENES.map((scene, index) => {
          const Heading = index === 0 ? "h1" : "h2";
          return (
            <section
              key={scene.eye}
              ref={(node) => {
                sceneRefs.current[index] = node;
              }}
              className="house__page"
              data-index={index}
              data-night={scene.night ? "true" : undefined}
              style={{ ["--base" as string]: HOUSE_PAL[index][0] }}
              aria-labelledby={`house-h-${index}`}
            >
              <div className="house__copy">
                <p className="house__eye">{t(scene.eye)}</p>
                <Heading id={`house-h-${index}`}>
                  {t(scene.title)} <em>{t(scene.accent)}</em>
                </Heading>
                <p>{t(scene.body)}</p>
                {scene.brigade ? (
                  <ul className="house__people" aria-label={t("house-brigade")}>
                    {BRIGADE.map(([name, role]) => (
                      <li key={name}>
                        <b>{name}</b>
                        <span>{t(role)}</span>
                      </li>
                    ))}
                  </ul>
                ) : null}
                <div className="house__actions">
                  {scene.hero || index === SCENES.length - 1 ? (
                    <button type="button" className="house__stone" onClick={start}>
                      {t("get-started")}
                    </button>
                  ) : (
                    <button type="button" className="house__light" onClick={() => scrollToScene(index + 1)}>
                      {t("house-next")}
                    </button>
                  )}
                  {scene.hero ? (
                    <Link className="house__light" to="/login">
                      {t("login")}
                    </Link>
                  ) : null}
                </div>
                {scene.hero ? <p className="house__note">{t("house-scroll")}</p> : null}
              </div>
            </section>
          );
        })}

        <footer ref={endRef} className="house__end">
          <div className="house__copy">
            <p className="house__eye">MASSCER · The Intelligence House</p>
            <h2>
              {t("house-end-title")} <em>{t("house-end-accent")}</em>
            </h2>
            <p>{t("house-end-body")}</p>
            <div className="house__actions">
              <button type="button" className="house__light" onClick={start}>
                {t("get-started")}
              </button>
              <Link to="/login">{t("login")}</Link>
              <Link to="/privacy">{t("legal-privacy-link")}</Link>
              <Link to="/terms">{t("legal-terms-link")}</Link>
            </div>
          </div>
        </footer>
      </main>

      <div className="house__dock">
        <div className="house__meter">
          <span>
            {pad(active + 1)} / {pad(SCENES.length)}
          </span>
          <div className="house__bar" aria-hidden="true">
            <span style={{ transform: `scaleX(${(active + 1) / SCENES.length})` }} />
          </div>
        </div>
        <div className="house__meter">
          <button
            type="button"
            onClick={() => setPaused((value) => !value)}
            aria-label={paused ? t("house-play") : t("house-pause")}
          >
            {paused ? t("house-play") : t("house-pause")}
          </button>
          <button type="button" onClick={() => scrollToScene(active + 1)} aria-label={t("house-next")}>
            ↓
          </button>
        </div>
      </div>
    </div>
  );
}
