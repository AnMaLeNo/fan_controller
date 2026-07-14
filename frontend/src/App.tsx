import {
  AppShell,
  Dial,
  EventLog,
  Hero,
  LoadingSpinner,
  MetaFooter,
  Panel,
  PanelGrid,
  PresetGroup,
  Slider,
  StatusPill,
  StatusReadout,
  ThemeToggle,
  TopBar,
  postCommand,
  timeFormatter,
  useCommand,
  useDeviceStream,
  useTheme
} from 'aruids';
import type { EventLogEntry, StatusTone } from 'aruids';
import { Fan } from 'lucide-react';
import { useEffect, useMemo, useRef, useState } from 'react';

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

// Mesure temps réel remontée par l'ESP (consigne appliquée + RPM du tachymètre).
type Measured = {
  percent: number | null;
  rpm: number | null;
  timestamp: Date;
};

// Événement structuré reçu de l'ESP (relayé tel quel par l'API via SSE).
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

// Transforme l'événement ESP en libellé lisible pour le journal ; la
// télémétrie est consommée à part (jauge RPM) et ne produit pas d'entrée.
function describeEspEvent(data: EspEvent): { label: string; isError: boolean } | null {
  switch (data.event) {
    case 'telemetry':
      return null;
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

const rpmFormatter = new Intl.NumberFormat('fr-FR');

const SPEED_PRESETS = [
  { value: 0, label: 'Arrêt' },
  { value: 25, label: '25 %' },
  { value: 50, label: '50 %' },
  { value: 75, label: '75 %' },
  { value: 100, label: 'Max' }
];

// Délai avant l'envoi de la consigne pendant un glissement du curseur :
// évite de mitrailler l'API à chaque pixel parcouru.
const SLIDER_DEBOUNCE_MS = 350;

export default function App() {
  const { theme, toggleTheme } = useTheme('fan-controller-theme');
  const [target, setTarget] = useState(0);
  const [measured, setMeasured] = useState<Measured | null>(null);

  // Dernière consigne réellement transmise : le debounce ne renvoie que ce qui
  // a changé, et la synchronisation initiale ne déclenche aucun envoi tant que
  // l'utilisateur n'a pas touché au curseur (interactedRef).
  const lastSentRef = useRef<number | null>(null);
  const interactedRef = useRef(false);

  const command = useCommand((speed: number) =>
    postCommand<ApiSuccess>('/api/fan', { speed })
  );

  // Flux SSE : retours réels de l'ESP relayés par l'API (topic bureau/fan/log).
  // La télémétrie alimente la jauge RPM ; les autres événements, le journal.
  const stream = useDeviceStream<EspEvent>({
    url: '/api/events',
    describeEvent: describeEspEvent,
    onEvent: (data) => {
      if (data.event !== 'telemetry') return;
      setMeasured({
        percent: typeof data.percent === 'number' ? data.percent : null,
        rpm: typeof data.rpm === 'number' ? data.rpm : null,
        timestamp: data.timestamp ? new Date(data.timestamp) : new Date()
      });
    }
  });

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

  const sendSpeed = (speed: number) => {
    lastSentRef.current = speed;
    void command.run(speed);
  };

  // Envoi debouncé de la consigne pendant la manipulation du curseur.
  useEffect(() => {
    if (!interactedRef.current) return;
    if (target === lastSentRef.current) return;
    const timer = window.setTimeout(() => {
      sendSpeed(target);
    }, SLIDER_DEBOUNCE_MS);
    return () => window.clearTimeout(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [target]);

  // Preset : consigne envoyée immédiatement (sendSpeed fixe lastSentRef, donc
  // le debounce déclenché par setTarget ne double pas l'envoi).
  const applyPreset = (speed: number) => {
    interactedRef.current = true;
    setTarget(speed);
    sendSpeed(speed);
  };

  const isBusy = command.isBusy;

  const controllerStatusLabel =
    stream.isDeviceOnline === null
      ? 'État du contrôleur inconnu'
      : stream.isDeviceOnline
        ? 'Contrôleur en ligne'
        : 'Contrôleur hors ligne';

  const status = useMemo((): { tone: StatusTone; label: string; detail: string } => {
    if (command.requestState === 'pending' && command.pendingInput !== null) {
      return {
        tone: 'pending',
        label: 'Transmission…',
        detail: `Consigne ${command.pendingInput} %`
      };
    }
    if (command.requestState === 'success' && command.lastResult) {
      return {
        tone: 'success',
        label: 'Consigne envoyée',
        detail: `${command.lastResult.input} % · ${timeFormatter.format(command.lastResult.timestamp)}`
      };
    }
    if (command.requestState === 'error' && command.lastResult) {
      return {
        tone: 'error',
        label: 'Échec de la commande',
        detail: command.lastResult.message
      };
    }
    return {
      tone: 'idle',
      label: 'Prêt',
      detail: `Consigne ${target} %`
    };
  }, [command.requestState, command.pendingInput, command.lastResult, target]);

  const commandEntries = useMemo(
    (): EventLogEntry[] =>
      command.logs.map((entry) => ({
        id: entry.id,
        label: `Consigne ${entry.input} %`,
        detail: entry.message,
        tone: entry.status,
        timestamp: entry.timestamp
      })),
    [command.logs]
  );

  const deviceEntries = useMemo(
    (): EventLogEntry[] =>
      stream.events.map((event) => ({
        id: event.id,
        label: event.label,
        tone: event.isError ? 'error' : 'success',
        timestamp: event.timestamp
      })),
    [stream.events]
  );

  const spinPercent = measured?.percent ?? null;
  // Rotation décorative : durée inversement proportionnelle au régime mesuré.
  const spinDuration =
    spinPercent !== null && spinPercent > 0
      ? `${Math.max(0.35, 2.6 - 0.022 * spinPercent).toFixed(2)}s`
      : undefined;
  const rpmLabel = measured && measured.rpm !== null ? rpmFormatter.format(measured.rpm) : '—';

  return (
    <AppShell>
      <TopBar icon={<Fan />} title="Fan Controller" subtitle="Bureau">
        <StatusPill
          state={stream.isDeviceOnline === null ? 'unknown' : stream.isDeviceOnline ? 'online' : 'offline'}
          label="Contrôleur"
          description={controllerStatusLabel}
        />
        <StatusPill
          state={stream.isStreamConnected ? 'online' : 'offline'}
          label={stream.isStreamConnected ? 'Temps réel' : 'Hors ligne'}
          description={
            stream.isStreamConnected ? 'Flux temps réel connecté' : 'Flux temps réel hors ligne'
          }
        />
        <ThemeToggle theme={theme} onToggle={toggleTheme} />
      </TopBar>

      <main className="content">
        <Hero label="Contrôle de la vitesse du ventilateur">
          <Dial spinDuration={spinDuration}>
            <Fan />
          </Dial>

          <div className="rpm-readout" role="status" aria-live="off">
            <p className="rpm-value">{rpmLabel}</p>
            <p className="rpm-caption">
              tr/min
              {measured && measured.percent !== null ? ` · PWM ${measured.percent} %` : ''}
            </p>
          </div>

          <div className="speed-control">
            <Slider
              value={target}
              onChange={(value) => {
                interactedRef.current = true;
                setTarget(value);
              }}
              label="Vitesse"
              valueLabel={
                <>
                  {isBusy ? <LoadingSpinner /> : null}
                  {target} %
                </>
              }
              description="Vitesse du ventilateur"
              valueText={`${target} %`}
            />
            <PresetGroup
              options={SPEED_PRESETS}
              value={target}
              onSelect={applyPreset}
              isDisabled={isBusy}
              label="Vitesses prédéfinies"
            />
          </div>

          <StatusReadout tone={status.tone} label={status.label} detail={status.detail} />
        </Hero>

        <PanelGrid>
          <Panel
            title="Journal local"
            headerExtra={
              command.logs.length > 0
                ? `${command.logs.length} entrée${command.logs.length > 1 ? 's' : ''}`
                : undefined
            }
          >
            <EventLog entries={commandEntries} emptyLabel="Aucune consigne envoyée" />
          </Panel>

          <Panel
            title="Retours du contrôleur"
            headerExtra={
              stream.events.length > 0
                ? `${stream.events.length} événement${stream.events.length > 1 ? 's' : ''}`
                : undefined
            }
          >
            <EventLog entries={deviceEntries} emptyLabel="En attente du contrôleur" />
          </Panel>
        </PanelGrid>
      </main>

      <MetaFooter label="MQTT" code="bureau/fan/speed/set" />
    </AppShell>
  );
}
