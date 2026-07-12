import { Fan, LoaderCircle, Moon, Sun } from 'lucide-react';
import { useEffect, useMemo, useRef, useState } from 'react';
import type { CSSProperties } from 'react';

type RequestState = 'idle' | 'pending' | 'success' | 'error';
type Theme = 'dark' | 'light';

const THEME_STORAGE_KEY = 'fan-controller-theme';
const themeColors: Record<Theme, string> = {
  dark: '#0a0a0c',
  light: '#f7f7f8'
};

// Le script inline d'index.html applique le thème avant le premier rendu
// (anti-flash) ; on relit l'attribut pour démarrer React synchronisé.
function getInitialTheme(): Theme {
  const applied = document.documentElement.dataset.theme;
  if (applied === 'light' || applied === 'dark') return applied;
  return window.matchMedia('(prefers-color-scheme: light)').matches ? 'light' : 'dark';
}

type ApiSuccess = {
  status: string;
  message: string;
  topic: string;
  speed: number;
  timestamp: string;
};

// Réponse de GET /api/fan : dernière télémétrie connue côté API.
type FanState = {
  percent: number | null;
  rpm: number | null;
  timestamp: string | null;
};

type CommandLog = {
  id: string;
  speed: number;
  status: Exclude<RequestState, 'idle' | 'pending'>;
  message: string;
  timestamp: Date;
};

type DeviceEvent = {
  id: string;
  kind: 'speed_set' | 'error' | 'raw';
  label: string;
  isError: boolean;
  timestamp: Date;
};

// Mesure temps réel remontée par l'ESP (consigne appliquée + RPM du tachymètre).
type Measured = {
  percent: number | null;
  rpm: number | null;
  timestamp: Date;
};

// Événement structuré reçu de l'ESP (relayé tel quel par l'API via SSE).
// `status` est produit par l'API depuis le topic de présence (naissance/LWT).
type EspEvent = {
  event: 'speed_set' | 'telemetry' | 'error' | 'raw' | 'status';
  percent?: number;
  rpm?: number;
  reason?: string;
  message?: string;
  online?: boolean;
  timestamp: string;
};

const errorReasons: Record<string, string> = {
  invalid_speed: 'Consigne invalide',
  payload_too_large: 'Message trop volumineux'
};

// Transforme l'événement ESP en libellé lisible pour l'UI.
function describeEspEvent(data: EspEvent): { label: string; isError: boolean } {
  switch (data.event) {
    case 'speed_set':
      return {
        label:
          typeof data.percent === 'number'
            ? `Consigne appliquée — ${data.percent} %`
            : 'Consigne appliquée',
        isError: false
      };
    case 'error':
      return { label: errorReasons[data.reason ?? ''] ?? `Erreur : ${data.reason ?? 'inconnue'}`, isError: true };
    default:
      return { label: data.message ?? 'Événement', isError: false };
  }
}

// Identifiants des entrées de journaux (clés React). crypto.randomUUID()
// n'est disponible qu'en contexte sécurisé (HTTPS ou localhost) : servie en
// HTTP sur le LAN, la fonction n'existe pas et ferait planter l'application.
// Un compteur horodaté suffit ici (unicité par session seulement).
let eventIdCounter = 0;
function nextEventId(): string {
  eventIdCounter += 1;
  return `${Date.now().toString(36)}-${eventIdCounter}`;
}

const timeFormatter = new Intl.DateTimeFormat('fr-FR', {
  hour: '2-digit',
  minute: '2-digit',
  second: '2-digit'
});

const rpmFormatter = new Intl.NumberFormat('fr-FR');

const SPEED_PRESETS = [0, 25, 50, 75, 100];

// Délai avant l'envoi de la consigne pendant un glissement du curseur :
// évite de mitrailler l'API à chaque pixel parcouru.
const SLIDER_DEBOUNCE_MS = 350;

// Fenêtre pendant laquelle on ignore la consigne reçue du contrôleur après
// notre propre envoi : la télémétrie est émise à 1 Hz, un tick antérieur à
// l'application de notre consigne peut donc arriver juste après elle et
// ferait faire un aller-retour au curseur.
const REMOTE_SYNC_GRACE_MS = 2000;

async function sendFanSpeed(speed: number): Promise<ApiSuccess> {
  const response = await fetch('/api/fan', {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json'
    },
    body: JSON.stringify({ speed })
  });

  const payload = await response.json().catch(() => null);

  if (!response.ok) {
    const errorMessage =
      payload && typeof payload.error === 'string'
        ? payload.error
        : `Erreur HTTP ${response.status}`;
    throw new Error(errorMessage);
  }

  return payload as ApiSuccess;
}

export default function App() {
  const [requestState, setRequestState] = useState<RequestState>('idle');
  const [pendingSpeed, setPendingSpeed] = useState<number | null>(null);
  const [lastResult, setLastResult] = useState<CommandLog | null>(null);
  const [logs, setLogs] = useState<CommandLog[]>([]);
  const [deviceEvents, setDeviceEvents] = useState<DeviceEvent[]>([]);
  const [streamConnected, setStreamConnected] = useState(false);
  // Présence du contrôleur (LWT MQTT relayé par l'API) ; null tant qu'aucun
  // état retenu n'est arrivé (ESP jamais vu par le broker).
  const [deviceOnline, setDeviceOnline] = useState<boolean | null>(null);
  const [theme, setTheme] = useState<Theme>(getInitialTheme);
  const [target, setTarget] = useState(0);
  const [measured, setMeasured] = useState<Measured | null>(null);

  // Dernière consigne réellement transmise : le debounce ne renvoie que ce qui
  // a changé, et la synchronisation initiale ne déclenche aucun envoi tant que
  // l'utilisateur n'a pas touché au curseur (interactedRef).
  const lastSentRef = useRef<number | null>(null);
  const interactedRef = useRef(false);

  // Miroirs en ref pour le flux SSE (effet monté une seule fois : les états
  // capturés par sa closure seraient figés au premier rendu).
  const targetRef = useRef(0);
  const pendingRef = useRef(false);
  const lastSentAtRef = useRef(0);

  useEffect(() => {
    targetRef.current = target;
  }, [target]);

  // Adopte une consigne venue d'ailleurs (autre appareil, consigne retenue
  // rejouée au contrôleur...) pour garder tous les curseurs synchronisés.
  // Jamais pendant une manipulation locale : ni glissement/debounce en cours,
  // ni requête en vol, ni dans la fenêtre de grâce qui suit notre envoi.
  const adoptRemotePercent = (percent: number) => {
    if (pendingRef.current) return;
    if (Date.now() - lastSentAtRef.current < REMOTE_SYNC_GRACE_MS) return;
    if (interactedRef.current && targetRef.current !== lastSentRef.current) return;
    if (targetRef.current === percent) return;
    // Aligne aussi la consigne "déjà transmise" pour que le debounce ne
    // renvoie pas en écho la valeur qu'on vient de recevoir.
    lastSentRef.current = percent;
    setTarget(percent);
  };

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    document
      .querySelector('meta[name="theme-color"]')
      ?.setAttribute('content', themeColors[theme]);
    try {
      localStorage.setItem(THEME_STORAGE_KEY, theme);
    } catch {
      // stockage indisponible (navigation privée) : le choix vaut pour la session
    }
  }, [theme]);

  // État initial : dernière télémétrie connue de l'API, pour afficher les RPM
  // et positionner le curseur sur la consigne courante dès le chargement.
  useEffect(() => {
    let cancelled = false;
    fetch('/api/fan')
      .then((response) => (response.ok ? (response.json() as Promise<FanState>) : null))
      .then((state) => {
        if (cancelled || !state) return;
        if (state.percent !== null || state.rpm !== null) {
          setMeasured({
            percent: state.percent,
            rpm: state.rpm,
            timestamp: state.timestamp ? new Date(state.timestamp) : new Date()
          });
        }
        if (state.percent !== null && !interactedRef.current) {
          setTarget(state.percent);
        }
      })
      .catch(() => {
        // API injoignable au chargement : le curseur démarre à 0, le flux SSE resynchronisera.
      });
    return () => {
      cancelled = true;
    };
  }, []);

  // Flux SSE : retours réels de l'ESP relayés par l'API (topic bureau/fan/log).
  // La télémétrie alimente la jauge RPM ; les autres événements, le journal.
  useEffect(() => {
    const source = new EventSource('/api/events');

    source.onopen = () => setStreamConnected(true);

    source.onmessage = (event) => {
      try {
        const data = JSON.parse(event.data) as EspEvent;
        if (data.event === 'status') {
          setDeviceOnline(data.online === true);
          return;
        }
        if (data.event === 'telemetry') {
          setMeasured({
            percent: typeof data.percent === 'number' ? data.percent : null,
            rpm: typeof data.rpm === 'number' ? data.rpm : null,
            timestamp: data.timestamp ? new Date(data.timestamp) : new Date()
          });
          if (typeof data.percent === 'number') {
            adoptRemotePercent(data.percent);
          }
          return;
        }
        // Acquittement d'une consigne : synchronisation immédiate du curseur
        // (sans attendre le prochain tick de télémétrie) si elle vient d'un
        // autre appareil.
        if (data.event === 'speed_set' && typeof data.percent === 'number') {
          adoptRemotePercent(data.percent);
        }
        const { label, isError } = describeEspEvent(data);
        // Calculé hors de la closure : le rétrécissement de type du `return`
        // ci-dessus ne survit pas à l'intérieur du callback de setState.
        const kind: DeviceEvent['kind'] =
          data.event === 'speed_set' ? 'speed_set' : data.event === 'error' ? 'error' : 'raw';
        setDeviceEvents((current) =>
          [
            {
              id: nextEventId(),
              kind,
              label,
              isError,
              timestamp: data.timestamp ? new Date(data.timestamp) : new Date()
            },
            ...current
          ].slice(0, 12)
        );
      } catch {
        // payload non-JSON ignoré
      }
    };

    source.onerror = () => setStreamConnected(false);

    return () => source.close();
  }, []);

  const runCommand = async (speed: number) => {
    lastSentRef.current = speed;
    lastSentAtRef.current = Date.now();
    pendingRef.current = true;
    setRequestState('pending');
    setPendingSpeed(speed);

    try {
      const result = await sendFanSpeed(speed);
      const entry: CommandLog = {
        id: nextEventId(),
        speed,
        status: 'success',
        message: result.message,
        timestamp: new Date(result.timestamp)
      };

      setLastResult(entry);
      setLogs((currentLogs) => [entry, ...currentLogs].slice(0, 8));
      setRequestState('success');
    } catch (error) {
      const entry: CommandLog = {
        id: nextEventId(),
        speed,
        status: 'error',
        message: error instanceof Error ? error.message : 'Commande non transmise',
        timestamp: new Date()
      };

      setLastResult(entry);
      setLogs((currentLogs) => [entry, ...currentLogs].slice(0, 8));
      setRequestState('error');
    } finally {
      // La fenêtre de grâce court à partir de la fin de la requête : la
      // télémétrie a ensuite REMOTE_SYNC_GRACE_MS pour refléter la consigne.
      lastSentAtRef.current = Date.now();
      pendingRef.current = false;
      setPendingSpeed(null);
    }
  };

  // Envoi debouncé de la consigne pendant la manipulation du curseur.
  useEffect(() => {
    if (!interactedRef.current) return;
    if (target === lastSentRef.current) return;
    const timer = window.setTimeout(() => {
      void runCommand(target);
    }, SLIDER_DEBOUNCE_MS);
    return () => window.clearTimeout(timer);
  }, [target]);

  // Preset : consigne envoyée immédiatement (runCommand fixe lastSentRef, donc
  // le debounce déclenché par setTarget ne double pas l'envoi).
  const applyPreset = (speed: number) => {
    interactedRef.current = true;
    setTarget(speed);
    void runCommand(speed);
  };

  const isBusy = requestState === 'pending';

  const controllerStatusLabel =
    deviceOnline === null
      ? 'État du contrôleur inconnu'
      : deviceOnline
        ? 'Contrôleur en ligne'
        : 'Contrôleur hors ligne';

  const status = useMemo(() => {
    if (requestState === 'pending' && pendingSpeed !== null) {
      return {
        tone: 'pending',
        label: 'Transmission…',
        detail: `Consigne ${pendingSpeed} %`
      };
    }
    if (requestState === 'success' && lastResult) {
      return {
        tone: 'success',
        label: 'Consigne envoyée',
        detail: `${lastResult.speed} % · ${timeFormatter.format(lastResult.timestamp)}`
      };
    }
    if (requestState === 'error' && lastResult) {
      return {
        tone: 'error',
        label: 'Échec de la commande',
        detail: lastResult.message
      };
    }
    return {
      tone: 'idle',
      label: 'Prêt',
      detail: `Consigne ${target} %`
    };
  }, [requestState, pendingSpeed, lastResult, target]);

  const spinPercent = measured?.percent ?? null;
  // Rotation décorative : durée inversement proportionnelle au régime mesuré.
  const spinStyle =
    spinPercent !== null && spinPercent > 0
      ? { animationDuration: `${Math.max(0.35, 2.6 - 0.022 * spinPercent).toFixed(2)}s` }
      : undefined;
  const rpmLabel = measured && measured.rpm !== null ? rpmFormatter.format(measured.rpm) : '—';

  return (
    <div className="app">
      <header className="topbar">
        <div className="brand">
          <span className="brand-mark" aria-hidden="true">
            <Fan />
          </span>
          <div className="brand-text">
            <h1>Fan Controller</h1>
            <span>Bureau</span>
          </div>
        </div>
        <div className="topbar-actions">
          <span
            className={`link-status ${deviceOnline === null ? '' : deviceOnline ? 'online' : 'offline'}`}
            role="status"
            aria-label={controllerStatusLabel}
            title={controllerStatusLabel}
          >
            <span className="link-dot" aria-hidden="true" />
            <span className="link-label">Contrôleur</span>
          </span>
          <span
            className={`link-status ${streamConnected ? 'online' : 'offline'}`}
            role="status"
            aria-label={streamConnected ? 'Flux temps réel connecté' : 'Flux temps réel hors ligne'}
            title={streamConnected ? 'Flux temps réel connecté' : 'Flux temps réel hors ligne'}
          >
            <span className="link-dot" aria-hidden="true" />
            <span className="link-label">{streamConnected ? 'Temps réel' : 'Hors ligne'}</span>
          </span>
          <button
            type="button"
            className="theme-button"
            onClick={() => setTheme((current) => (current === 'dark' ? 'light' : 'dark'))}
            aria-label={theme === 'dark' ? 'Passer au thème clair' : 'Passer au thème sombre'}
            title={theme === 'dark' ? 'Thème clair' : 'Thème sombre'}
          >
            {theme === 'dark' ? <Sun aria-hidden="true" /> : <Moon aria-hidden="true" />}
          </button>
        </div>
      </header>

      <main className="content">
        <section className="hero" aria-label="Contrôle de la vitesse du ventilateur">
          <div className={`fan-visual ${spinStyle ? 'spinning' : ''}`} aria-hidden="true">
            <span className="fan-blades" style={spinStyle}>
              <Fan />
            </span>
          </div>

          <div className="rpm-readout" role="status" aria-live="off">
            <p className="rpm-value">{rpmLabel}</p>
            <p className="rpm-caption">
              tr/min
              {measured && measured.percent !== null ? ` · PWM ${measured.percent} %` : ''}
            </p>
          </div>

          <div className="speed-control">
            <div className="speed-head">
              <span>Vitesse</span>
              <strong>
                {isBusy ? <LoaderCircle className="spin head-spinner" aria-hidden="true" /> : null}
                {target} %
              </strong>
            </div>
            <input
              type="range"
              className="speed-slider"
              min={0}
              max={100}
              step={1}
              value={target}
              onChange={(event) => {
                interactedRef.current = true;
                setTarget(Number(event.target.value));
              }}
              style={{ '--fill': `${target}%` } as CSSProperties}
              aria-label="Vitesse du ventilateur"
              aria-valuetext={`${target} %`}
            />
            <div className="presets" role="group" aria-label="Vitesses prédéfinies">
              {SPEED_PRESETS.map((preset) => (
                <button
                  key={preset}
                  type="button"
                  className={`preset ${target === preset ? 'active' : ''}`}
                  disabled={isBusy}
                  onClick={() => applyPreset(preset)}
                >
                  {preset === 0 ? 'Arrêt' : preset === 100 ? 'Max' : `${preset} %`}
                </button>
              ))}
            </div>
          </div>

          <div className="status" role="status" aria-live="polite">
            <p className={`status-label ${status.tone}`}>{status.label}</p>
            <p className="status-detail">{status.detail}</p>
          </div>
        </section>

        <div className="panels">
          <section className="panel" aria-labelledby="logs-title">
            <header className="panel-heading">
              <h2 id="logs-title">Journal local</h2>
              {logs.length > 0 && (
                <span>
                  {logs.length} entrée{logs.length > 1 ? 's' : ''}
                </span>
              )}
            </header>
            {logs.length === 0 ? (
              <p className="empty">Aucune consigne envoyée</p>
            ) : (
              <ol className="rows">
                {logs.map((entry) => (
                  <li key={entry.id}>
                    <span className={`row-dot ${entry.status}`} aria-hidden="true" />
                    <div className="row-body">
                      <div className="row-line">
                        <strong>Consigne {entry.speed} %</strong>
                        <time>{timeFormatter.format(entry.timestamp)}</time>
                      </div>
                      <small title={entry.message}>{entry.message}</small>
                    </div>
                  </li>
                ))}
              </ol>
            )}
          </section>

          <section className="panel" aria-labelledby="device-title">
            <header className="panel-heading">
              <h2 id="device-title">Retours du contrôleur</h2>
              {deviceEvents.length > 0 && (
                <span>
                  {deviceEvents.length} événement{deviceEvents.length > 1 ? 's' : ''}
                </span>
              )}
            </header>
            {deviceEvents.length === 0 ? (
              <p className="empty">En attente du contrôleur</p>
            ) : (
              <ol className="rows">
                {deviceEvents.map((event) => (
                  <li key={event.id}>
                    <span className={`row-dot ${event.isError ? 'error' : 'success'}`} aria-hidden="true" />
                    <div className="row-body">
                      <div className="row-line">
                        <strong>{event.label}</strong>
                        <time>{timeFormatter.format(event.timestamp)}</time>
                      </div>
                    </div>
                  </li>
                ))}
              </ol>
            )}
          </section>
        </div>
      </main>

      <footer className="meta">
        <span>MQTT</span>
        <code>bureau/fan/speed/set</code>
      </footer>
    </div>
  );
}
