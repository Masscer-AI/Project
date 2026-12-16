import { useEffect, useId, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { useTranslation } from "react-i18next";
import { LanguageSwitcher } from "../LanguageSwitcher";
import { Crystal, Wires } from "./atmosphere";
import "./iris.css";

const APP_URL = "https://app.masscer.ai";
const TINTS = ["#c3a4ff", "#9be4e5", "#a6c9ff", "#e1c39b", "#efa9d5", "#c4a3ff", "#acdcca"];

type IrisScene = {
  agent: string;
  role: string;
  label: string;
  tag: string;
  lede: string;
  hero?: boolean;
  title?: string;
  accent?: string;
  sample?: string;
};

const SCENES: IrisScene[] = [
  { agent: "Noir", role: "iris-role-0", label: "iris-label-0", tag: "iris-tag-0", lede: "iris-lede-0", hero: true },
  {
    agent: "Radar",
    role: "iris-role-1",
    label: "iris-label-1",
    tag: "iris-tag-1",
    title: "iris-title-1",
    accent: "iris-accent-1",
    lede: "iris-lede-1",
    sample: "iris-sample-1",
  },
  {
    agent: "Trama",
    role: "iris-role-2",
    label: "iris-label-2",
    tag: "iris-tag-2",
    title: "iris-title-2",
    accent: "iris-accent-2",
    lede: "iris-lede-2",
    sample: "iris-sample-2",
  },
  {
    agent: "Lupa",
    role: "iris-role-3",
    label: "iris-label-3",
    tag: "iris-tag-3",
    title: "iris-title-3",
    accent: "iris-accent-3",
    lede: "iris-lede-3",
    sample: "iris-sample-3",
  },
  {
    agent: "Lienzo",
    role: "iris-role-4",
    label: "iris-label-4",
    tag: "iris-tag-4",
    title: "iris-title-4",
    accent: "iris-accent-4",
    lede: "iris-lede-4",
    sample: "iris-sample-4",
  },
  {
    agent: "Ritmo",
    role: "iris-role-5",
    label: "iris-label-5",
    tag: "iris-tag-5",
    title: "iris-title-5",
    accent: "iris-accent-5",
    lede: "iris-lede-5",
    sample: "iris-sample-5",
  },
  {
    agent: "Nexo",
    role: "iris-role-6",
    label: "iris-label-6",
    tag: "iris-tag-6",
    title: "iris-title-6",
    accent: "iris-accent-6",
    lede: "iris-lede-6",
    sample: "iris-sample-6",
  },
];

const NAV = [
  { key: "iris-nav-agents", go: 2 },
  { key: "iris-nav-chat", go: 6 },
  { key: "iris-nav-whatsapp", go: 6 },
  { key: "iris-nav-studio", go: 4 },
] as const;

const LAST = SCENES.length - 1;

function pad(n: number) {
  return String(n).padStart(2, "0");
}

function CatMark() {
  const id = useId().replace(/:/g, "");
  return (
    <svg className="iris__cat" width="35" height="35" viewBox="0 0 48 48" aria-hidden="true">
      <defs>
        <linearGradient id={id} x2="0.8" y2="1">
          <stop stopColor="#fff" />
          <stop offset="0.45" stopColor="#9075c8" />
          <stop offset="1" stopColor="#eadbff" />
        </linearGradient>
      </defs>
      <path
        d="M5 21 6 5Q7 3 17 12Q24 10 31 12Q41 3 42 5L43 21C51 45 -3 45 5 21Z"
        fill="#110f1b"
        stroke={`url(#${id})`}
        strokeWidth="2.2"
      />
      <path d="M9 17 9 10 15 15M39 17 39 10 33 15" fill="#a27af5" />
      <ellipse cx="16.5" cy="24.5" rx="2.7" ry="4.6" fill="#d5baff" />
      <ellipse cx="31.5" cy="24.5" rx="2.7" ry="4.6" fill="#d5baff" />
      <path d="m22 30 2 1 2-1" stroke="#ddadff" fill="none" strokeLinecap="round" strokeWidth="1.7" />
    </svg>
  );
}

export function IrisHome() {
  const { t } = useTranslation();
  const pagesRef = useRef<HTMLElement>(null);
  const dialogRef = useRef<HTMLDialogElement>(null);
  const indexRef = useRef(0);
  const linearRef = useRef(false);
  const pausedRef = useRef(false);
  const busy = useRef(false);
  const [index, setIndex] = useState(0);
  const [linear, setLinear] = useState(false);
  const [paused, setPaused] = useState(false);

  useEffect(() => {
    const query = window.matchMedia("(prefers-reduced-motion: reduce)");
    if (!query.matches) return;
    setLinear(true);
    setPaused(true);
    linearRef.current = true;
    pausedRef.current = true;
  }, []);

  useEffect(() => {
    const el = pagesRef.current;
    if (!el || !linear) return;
    const onScroll = () => {
      const scenes = el.querySelectorAll<HTMLElement>(".iris__scene");
      const top = el.getBoundingClientRect().top;
      let next = 0;
      scenes.forEach((scene, i) => {
        if (scene.getBoundingClientRect().top - top <= el.clientHeight * 0.35) next = i;
      });
      if (next !== indexRef.current) {
        indexRef.current = next;
        setIndex(next);
      }
    };
    el.addEventListener("scroll", onScroll, { passive: true });
    return () => el.removeEventListener("scroll", onScroll);
  }, [linear]);

  const revealFooter = () => {
    document.getElementById("iris-foot")?.scrollIntoView({
      behavior: pausedRef.current ? "auto" : "smooth",
      block: "start",
    });
  };

  const go = (n: number) => {
    const next = Math.max(0, Math.min(LAST, n));
    if (dialogRef.current?.open) dialogRef.current.close();
    if (linearRef.current) {
      indexRef.current = next;
      setIndex(next);
      document.getElementById(`iris-scene-${next}`)?.scrollIntoView({
        behavior: pausedRef.current ? "auto" : "smooth",
        block: "start",
      });
      return;
    }
    if (next === indexRef.current || busy.current) {
      pagesRef.current?.scrollTo({ top: 0 });
      return;
    }
    busy.current = true;
    indexRef.current = next;
    setIndex(next);
    pagesRef.current?.scrollTo({ top: 0 });
    window.setTimeout(() => {
      busy.current = false;
    }, 680);
  };

  const atEdge = (dir: number) => {
    const el = pagesRef.current;
    if (!el) return true;
    if (dir > 0) return el.scrollTop + el.clientHeight >= el.scrollHeight - 4;
    return el.scrollTop <= 2;
  };

  const step = (dir: number) => {
    if (dir > 0 && indexRef.current === LAST) {
      revealFooter();
      return;
    }
    if (dir < 0 && indexRef.current === 0 && atEdge(-1)) return;
    if (linearRef.current) {
      go(indexRef.current + dir);
      return;
    }
    const el = pagesRef.current;
    if (el && !atEdge(dir)) {
      el.scrollBy({
        top: dir * el.clientHeight * 0.8,
        behavior: pausedRef.current ? "auto" : "smooth",
      });
      return;
    }
    go(indexRef.current + dir);
  };

  useEffect(() => {
    let acc = 0;
    let last = 0;
    let locked = false;

    const onWheel = (e: WheelEvent) => {
      if (linearRef.current || dialogRef.current?.open) return;
      if (e.ctrlKey || Math.abs(e.deltaX) > Math.abs(e.deltaY)) return;
      const dir = Math.sign(e.deltaY);
      if (!dir) return;
      const now = performance.now();
      if (now - last > 165) {
        acc = 0;
        locked = false;
      }
      last = now;
      if (busy.current || locked) {
        e.preventDefault();
        return;
      }
      if (!atEdge(dir)) {
        if (pagesRef.current) pagesRef.current.scrollTop += e.deltaY;
        e.preventDefault();
        return;
      }
      e.preventDefault();
      acc += e.deltaY * (e.deltaMode ? 24 : 1);
      if (Math.abs(acc) > 34) {
        locked = true;
        step(dir);
      }
    };

    let touch: { x: number; y: number; down: boolean; up: boolean } | null = null;
    const onTouchStart = (e: TouchEvent) => {
      touch = null;
      if (linearRef.current || busy.current || dialogRef.current?.open || e.touches.length !== 1) return;
      const p = e.touches[0];
      touch = { x: p.clientX, y: p.clientY, down: atEdge(1), up: atEdge(-1) };
    };
    const onTouchEnd = (e: TouchEvent) => {
      if (!touch || dialogRef.current?.open || busy.current || linearRef.current) return;
      const p = e.changedTouches[0];
      const dy = touch.y - p.clientY;
      const dx = touch.x - p.clientX;
      if (Math.abs(dy) > 46 && Math.abs(dy) > Math.abs(dx) * 1.2) {
        if (dy > 0 ? touch.down : touch.up) step(Math.sign(dy));
      }
      touch = null;
    };

    const onKey = (e: KeyboardEvent) => {
      if (e.altKey || e.ctrlKey || e.metaKey) return;
      if (dialogRef.current?.open) return;
      if (linearRef.current) return;
      const target = e.target as HTMLElement | null;
      if (target?.closest("input, textarea, select")) return;
      if (e.key === "ArrowDown" || e.key === "PageDown" || e.key === "ArrowRight" || e.key === " ") {
        e.preventDefault();
        step(1);
      } else if (e.key === "ArrowUp" || e.key === "PageUp" || e.key === "ArrowLeft") {
        e.preventDefault();
        step(-1);
      } else if (e.key === "Home") {
        e.preventDefault();
        go(0);
      } else if (e.key === "End") {
        e.preventDefault();
        go(LAST);
      }
    };

    window.addEventListener("wheel", onWheel, { passive: false });
    window.addEventListener("touchstart", onTouchStart, { passive: true });
    window.addEventListener("touchend", onTouchEnd, { passive: true });
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("wheel", onWheel);
      window.removeEventListener("touchstart", onTouchStart);
      window.removeEventListener("touchend", onTouchEnd);
      window.removeEventListener("keydown", onKey);
    };
  }, []);

  const scene = SCENES[index];
  const hint =
    index === LAST ? t("iris-hint-end") : index === 0 ? t("iris-hint-start") : SCENES[index + 1].agent;

  const toggleLinear = () => {
    const next = !linearRef.current;
    linearRef.current = next;
    setLinear(next);
    if (dialogRef.current?.open) dialogRef.current.close();
    if (next) {
      window.setTimeout(() => {
        document.getElementById(`iris-scene-${indexRef.current}`)?.scrollIntoView({ block: "start" });
      }, 30);
    } else {
      pagesRef.current?.scrollTo({ top: 0 });
    }
  };

  const renderScene = (i: number) => {
    const item = SCENES[i];
    return (
      <section
        key={item.agent}
        className={`iris__scene${item.hero ? " iris__hero" : ""}`}
        id={`iris-scene-${i}`}
        aria-label={t(item.label)}
      >
        <div className="iris__copy">
          <p className="iris__tag">{t(item.tag)}</p>
          {item.hero ? (
            <h1 className="iris__signature">
              <strong>MASSCER</strong>
              <i>Agents</i>
            </h1>
          ) : (
            <h2 className="iris__title">
              {t(item.title ?? "")}
              <br />
              <i>{t(item.accent ?? "")}</i>
            </h2>
          )}
          <p className="iris__lede">
            {item.hero ? <b>{t("iris-lede-0-lead")} </b> : null}
            {t(item.lede)}
          </p>
          {item.sample ? (
            <div className="iris__sample">
              <span className="iris__kicker">{t("iris-sample-kicker")}</span>
              <p>{t(item.sample)}</p>
            </div>
          ) : null}
          {item.hero ? (
            <>
              <div className="iris__actions">
                <a className="iris__pill iris__pill--main" href={`${APP_URL}/signup`}>
                  {t("iris-cta")} ↗
                </a>
                <a className="iris__textlink" href={`${APP_URL}/login`}>
                  {t("nav-login")}
                </a>
              </div>
              <small className="iris__note">{t("hero-no-card")}</small>
              <button type="button" className="iris__try" onClick={() => go(1)}>
                <span>
                  <small>{t("iris-try-kicker")}</small>
                  {t("iris-try-quote")}
                </span>
                <span className="iris__icon" aria-hidden="true">
                  →
                </span>
              </button>
            </>
          ) : (
            <div className="iris__actions">
              <a className="iris__pill iris__pill--main" href={`${APP_URL}/signup`}>
                {t("iris-cta")} ↗
              </a>
              {i < LAST ? (
                <button type="button" className="iris__textlink" onClick={() => go(i + 1)}>
                  {SCENES[i + 1].agent} →
                </button>
              ) : null}
            </div>
          )}
        </div>
      </section>
    );
  };

  return (
    <div
      className={`iris${linear ? " is-linear" : ""}${paused ? " is-paused" : ""}`}
      style={{ ["--tint" as string]: linear ? TINTS[0] : TINTS[index] }}
    >
      <a className="iris__skip" href="#iris-pages">
        {t("iris-skip")}
      </a>
      <div className="iris__ambient" aria-hidden="true" />
      <div className="iris__film" aria-hidden="true">
        <div className="iris__reel">
          <Crystal className="iris__crystal" />
        </div>
      </div>
      <p className="iris__credit">
        <i />
        {scene.agent} / {t(scene.role)}
      </p>
      {paused ? null : <Wires paused={paused} className="iris__wires" />}

      <header className="iris__header">
        <button type="button" className="iris__brand" onClick={() => go(0)} aria-label={t("iris-home")}>
          <CatMark />
          <span>
            MASSCER<sup>AI</sup>
          </span>
        </button>
        <nav className="iris__nav" aria-label={t("iris-nav")}>
          {NAV.map((item) => (
            <button key={item.key} type="button" onClick={() => go(item.go)}>
              {t(item.key)}
            </button>
          ))}
          <Link to="/about">{t("nav-about")}</Link>
        </nav>
        <div className="iris__account">
          <LanguageSwitcher />
          <a className="iris__login" href={`${APP_URL}/login`}>
            {t("nav-login")}
          </a>
          <a className="iris__pill iris__pill--main" href={`${APP_URL}/signup`}>
            {t("nav-get-started")}
          </a>
          <button
            type="button"
            className="iris__icon"
            aria-label={t("iris-menu")}
            onClick={() => dialogRef.current?.showModal()}
          >
            <svg viewBox="0 0 24 24" width="21" fill="none" stroke="currentColor" strokeWidth="1.5" aria-hidden="true">
              <path d="M3 9h18M3 15h18" />
            </svg>
          </button>
        </div>
      </header>

      <main id="iris-pages" className="iris__pages" ref={pagesRef} tabIndex={-1} aria-label={t("iris-main")}>
        {linear ? SCENES.map((_, i) => renderScene(i)) : renderScene(index)}
        {linear || index === LAST ? (
          <footer id="iris-foot" className="iris__foot">
            <div className="iris__foot-row">
              <button type="button" className="iris__brand" onClick={() => go(0)}>
                <CatMark />
                MASSCER
              </button>
              <button type="button" className="iris__quiet" onClick={toggleLinear}>
                {linear ? t("iris-cinematic") : t("iris-linear")}
              </button>
            </div>
            <nav className="iris__legal" aria-label={t("footer-legal-aria")}>
              <Link to="/about">{t("footer-about")}</Link>
              <Link to="/privacy">{t("footer-privacy")}</Link>
              <Link to="/terms">{t("footer-terms")}</Link>
              <a href="mailto:masscer.ai@gmail.com">{t("footer-contact")}</a>
            </nav>
            <p className="iris__note">© 2026 Masscer AI</p>
          </footer>
        ) : null}
      </main>

      <div className="iris__dock">
        <div className="iris__meter">
          <div className="iris__count">
            {pad(index + 1)} <span>/ {pad(SCENES.length)}</span>
          </div>
          <nav className="iris__track" aria-label={t("iris-scenes")}>
            {SCENES.map((item, i) => (
              <button
                key={item.agent}
                type="button"
                aria-label={`${i + 1}. ${t(item.label)}`}
                aria-current={i === index ? "true" : undefined}
                onClick={() => go(i)}
              />
            ))}
          </nav>
        </div>
        <button type="button" className="iris__next" onClick={() => step(1)} aria-label={t("iris-next")}>
          <span>{hint}</span>
          <svg width="21" height="21" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" aria-hidden="true">
            <path d="M12 3v17m-7-7 7 7 7-7" />
          </svg>
        </button>
        <button
          type="button"
          className="iris__icon"
          aria-label={paused ? t("iris-resume") : t("iris-pause")}
          onClick={() => {
            pausedRef.current = !pausedRef.current;
            setPaused(pausedRef.current);
          }}
        >
          {paused ? "▶" : "❚❚"}
        </button>
      </div>

      <p className="iris__sr" role="status">
        {t("iris-status", {
          current: index + 1,
          total: SCENES.length,
          agent: scene.agent,
          label: t(scene.label),
        })}
      </p>

      <dialog ref={dialogRef} className="iris__dialog" aria-labelledby="iris-menu-title">
        <div className="iris__dialog-bar">
          <span className="iris__kicker">Masscer Agents</span>
          <button type="button" className="iris__icon" aria-label={t("iris-close")} onClick={() => dialogRef.current?.close()}>
            ✕
          </button>
        </div>
        <h2 id="iris-menu-title">{t("iris-menu")}</h2>
        <div className="iris__menu-list">
          {SCENES.map((item, i) => (
            <button key={item.agent} type="button" onClick={() => go(i)}>
              <span>
                {pad(i + 1)} {t(item.label)}
              </span>
              <span>{item.agent}</span>
            </button>
          ))}
        </div>
        <div className="iris__menu-links">
          <Link to="/about" onClick={() => dialogRef.current?.close()}>
            {t("nav-about")}
          </Link>
          <Link to="/privacy" onClick={() => dialogRef.current?.close()}>
            {t("nav-privacy")}
          </Link>
          <Link to="/terms" onClick={() => dialogRef.current?.close()}>
            {t("nav-terms")}
          </Link>
        </div>
        <button type="button" className="iris__textlink" onClick={toggleLinear}>
          {linear ? t("iris-cinematic") : t("iris-linear")}
        </button>
      </dialog>
    </div>
  );
}
