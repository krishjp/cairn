import React, { useCallback, useEffect, useRef, useState, useSyncExternalStore } from 'react';
import { AppState, ActivityIndicator, type ScrollView, StyleSheet, Text, TextInput, TouchableOpacity, View } from 'react-native';
import { Ionicons } from '@expo/vector-icons';
import { router, useFocusEffect } from 'expo-router';
import { OffTrailNote } from '../components/OffTrailNote';
import { PeopleHeader } from '../components/People';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { PageScroll } from '../components/PageScroll';
import { SCROLL_EDGES, Screen } from '../components/Screen';
import { TrimSheet } from '../components/TrimSheet';
import { Colors } from '../constants/Colors';
import { DISMISS_KEYBOARD, Radius, Spacing } from '../constants/Layout';
import { useAuth } from '../context/AuthContext';
import { useFocusBorder } from '../hooks/useFocusBorder';
import { usePageTitle } from '../hooks/usePageTitle';
import { confirm, notify } from '../lib/dialogs';
import { formatMiles } from '../lib/format';
import { takePendingGuide } from '../lib/recorder/guideData';
import { LiveHike } from '../components/LiveHike';
import { Drive, detectDrive } from '../lib/recorder/drive';
import { keptPoints, totalMs, trackStats } from '../lib/recorder/export';
import { PRESETS, PRESET_IDS, PresetId } from '../lib/recorder/presets';
import {
  UnsavedPointsError,
  discardRecording,
  exportRecording,
  pauseRecording,
  resumeRecording,
  stalledReason,
  startRecording,
  stopRecording,
} from '../lib/recorder/recorder';
import { KEEP_DELETED_DAYS, daysLeft, type SessionSummary, type StoredPoint } from '../lib/recorder/store';
import { clock, formatElapsed, hasLostSignal, recordingState, saveProblemText, statusText } from '../lib/recorder/summary';
import { flushLive, getStore, liveSessionId, liveSince, saveProblem } from '../lib/recorder/task';
import { getSent, sendQueued, subscribeSent } from '../lib/recorder/sendQueued';
import { useReviews } from '../lib/reviewQueue';
import type { Added } from '../lib/recorder/upload';
import type { OffTrail } from '../lib/sections';
import { DEVICE } from '../lib/device';

const REFRESH_MS = 5000;

/** "87" -> 87. Null when empty or not a percentage. */
function parsePct(text: string): number | null {
  const n = Number(text.replace(',', '.'));
  return text.trim() !== '' && n >= 0 && n <= 100 ? n : null;
}

const startText = (session: SessionSummary) =>
  new Date(session.startedAt).toLocaleString(undefined, { weekday: 'short', month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' });

function daysLeftText(deletedAt: number) {
  const days = daysLeft(deletedAt, Date.now());
  return `removed for good in ${days} ${days === 1 ? 'day' : 'days'}`;
}

/** What has to be worked out from every point, kept until the points or the trim change. */
interface Measured {
  key: string;
  meters: number;
  hikingMs: number;
  movingMs: number;
  /** The newest point belongs to the current segment, so the clock can run on from it. */
  isCurrent: boolean;
  drive: Drive | null;
}

type Recording = SessionSummary & Measured;

// Outside the (app) group on purpose: recording must work with no account and no signal.
export default function Record() {
  usePageTitle('Record a hike');
  const insets = useSafeAreaInsets();
  const { user, api } = useAuth();
  const [recordings, setRecordings] = useState<Recording[]>([]);
  const [problem, setProblem] = useState<ReturnType<typeof saveProblem>>(null);
  const [preset, setPreset] = useState<PresetId>('balanced');
  const [startPct, setStartPct] = useState('');
  const [showBattery, setShowBattery] = useState(false);
  const [isBusy, setIsBusy] = useState(false);
  const sent = useSyncExternalStore(subscribeSent, getSent);
  const reviews = useReviews();
  // The points are read once, when the trim screen opens, so the refresh doesn't redraw its map
  const [trimming, setTrimming] = useState<{ session: Recording; points: StoredPoint[]; from: number | null; to: number | null } | null>(null);
  // What the latest uploads said; after a restart only what was stored is left
  const [added, setAdded] = useState<Record<number, Added>>({});
  // Shown first until the next one starts, so finishing leads on to trimming and adding it
  const [finishedId, setFinishedId] = useState<number | null>(null);
  const scroller = useRef<ScrollView>(null);
  // Set when this was opened from a trail's Start button
  const [guide, setGuide] = useState(takePendingGuide);
  const measured = useRef(new Map<number, Measured>());

  const measure = (session: SessionSummary): Measured => {
    // The driving question is only for a finished recording: nothing extra is worked out while recording
    const asksAboutDrive =
      session.endedAt !== null && session.addedAt === null && session.driveAnswered === null && session.trimFrom === null && session.trimTo === null;
    const key = [session.points, session.segment, session.trimFrom, session.trimTo, asksAboutDrive].join();
    let entry = measured.current.get(session.id);
    if (entry?.key !== key) {
      const points = getStore().points(session.id);
      entry = {
        key,
        ...trackStats(keptPoints(points, session)),
        isCurrent: points[points.length - 1]?.segment === session.segment,
        drive: asksAboutDrive ? detectDrive(points) : null,
      };
      measured.current.set(session.id, entry);
    }
    return entry;
  };

  const refresh = useCallback(() => {
    flushLive();
    setProblem(saveProblem());
    try {
      setRecordings(getStore().list().map((session) => ({ ...session, ...measure(session) })));
    } catch (e) {
      console.error('Could not read recordings:', e);
    }
  }, []);

  // Refresh only while someone is looking. The app keeps running in the background during a
  // recording, so a timer left on would use battery and spoil the measurement.
  useFocusEffect(
    useCallback(() => {
      let timer: ReturnType<typeof setInterval> | undefined;
      const update = (state: string) => {
        clearInterval(timer);
        if (state !== 'active') return;
        refresh();
        timer = setInterval(refresh, REFRESH_MS);
      };
      update(AppState.currentState);
      const subscription = AppState.addEventListener('change', update);
      return () => {
        clearInterval(timer);
        subscription.remove();
      };
    }, [refresh])
  );

  const run = async (failure: string, action: () => Promise<void>) => {
    setIsBusy(true);
    try {
      await action();
    } catch (e: any) {
      notify(failure, e.message);
    } finally {
      setIsBusy(false);
      refresh();
    }
  };

  // Asks first, so a tap in a pocket can't end a hike
  const handleFinish = async () => {
    if (!(await confirm('Finish this hike?', "A finished recording can't be continued. You can trim it afterwards.", 'Finish'))) return;
    run('Could not finish', async () => {
      const finishing = getStore().active()?.id ?? null;
      try {
        await stopRecording();
      } catch (e) {
        if (!(e instanceof UnsavedPointsError)) throw e;
        if (await confirm('Some points are not saved', `${e.message} Or finish now and lose them.`, 'Finish anyway')) {
          await stopRecording({ discardUnsaved: true });
        }
      }
      if (getStore().active()) return;
      setFinishedId(finishing);
      scroller.current?.scrollTo({ y: 0, animated: false });
    });
  };

  const handleDiscard = async () => {
    if (await confirm('Discard this hike?', `Recording stops. You can bring it back for ${KEEP_DELETED_DAYS} days, under recently deleted.`, 'Discard')) {
      run('Could not discard', discardRecording);
    }
  };

  // What has just been sent, from here or while this screen was closed
  useEffect(() => {
    setAdded((prev) => ({ ...sent.results, ...prev }));
    refresh();
  }, [sent, refresh]);

  // Queued first, so that nobody waits on a weak signal and nothing is lost if the app closes
  const handleAdd = (session: Recording) => {
    getStore().setQueued(session.id, user!.id);
    refresh();
    sendQueued(user!.id, api).catch((e) => console.error('Could not send hikes:', e));
  };

  /** The hiker said what to do about a trail this recording was trimmed off. */
  const handleSettled = async (session: Recording, hike: OffTrail, routeId?: number | null) => {
    setAdded((prev) => {
      const offTrail = prev[session.id].offTrail.filter((other) => other.activity_id !== hike.activity_id);
      return { ...prev, [session.id]: { ...prev[session.id], offTrail, trailName: null } };
    });
    if (hike.is_one_of_several) return;
    const moved = routeId === undefined ? await api(`/activities/${hike.activity_id}`).catch(() => null) : null;
    getStore().markAdded(session.id, user!.id, moved ? moved.trail.id : routeId === undefined ? session.routeId : routeId, session.addedAt!);
    refresh();
  };

  const handleDelete = async (session: Recording) => {
    const start = session.addedAt === null ? "It hasn't been added to your hikes." : 'It stays in your hikes.';
    if (await confirm('Delete recording?', `${start} You can bring the recording back for ${KEEP_DELETED_DAYS} days.`, 'Delete')) {
      getStore().setDeleted(session.id, Date.now());
      refresh();
    }
  };

  const handleRemove = async (session: Recording) => {
    const message = `The track and its battery log will be deleted from this ${DEVICE} now. This can't be undone.`;
    if (await confirm('Delete for good?', message, 'Delete for good')) {
      getStore().remove(session.id);
      refresh();
    }
  };

  const active = recordings.find((s) => s.endedAt === null);
  const state = recordingState(active ?? null, liveSessionId());
  const past = recordings.filter((s) => s.endedAt !== null && s.deletedAt === null);
  const deleted = recordings.filter((s) => s.deletedAt !== null);
  const finished = active ? undefined : past.find((s) => s.id === finishedId);
  const battery = { isOpen: showBattery, onToggle: () => setShowBattery((open) => !open) };

  const pastCard = (s: Recording) => (
      <PastRecording
        key={s.id}
        session={s}
        result={added[s.id]}
        userId={user?.id ?? null}
        disabled={isBusy}
        isAdding={sent.sending === s.id}
        addError={sent.errors[s.id]}
        hasReview={reviews.some((each) => each.sessionId === s.id && each.userId === user?.id)}
        onCancelAdd={() => {
          getStore().setQueued(s.id, null);
          refresh();
        }}
        battery={battery}
        onAdd={() => handleAdd(s)}
        onSettled={(hike, routeId) => handleSettled(s, hike, routeId)}
        onTrim={(from, to) => setTrimming({ session: s, points: getStore().points(s.id), from, to })}
        onApplyTrim={(from, to) => {
          getStore().setTrim(s.id, from, to);
          refresh();
        }}
        onKeepAll={() => {
          getStore().answerDrive(s.id);
          refresh();
        }}
        onEndPct={(pct) => getStore().setEndPct(s.id, pct)}
        onExport={() => run('Could not export', () => exportRecording(s.id))}
        onDelete={() => handleDelete(s)}
      />
  );

  // A hike under way has the whole screen
  if (active && state) {
    const notice =
      (problem && saveProblemText(problem, DEVICE)) ||
      (state === 'interrupted' && stalledReason()) ||
      (state === 'recording' && hasLostSignal(active) ? 'No GPS signal right now. Recording carries on when it returns.' : statusText(active, state, Date.now(), liveSince()));
    return (
      <LiveHike
        key={active.id}
        sessionId={active.id}
        state={state}
        points={active.points}
        time={active.hikingMs + (state === 'recording' && active.isCurrent && active.lastPointAt ? Date.now() - active.lastPointAt : 0)}
        meters={active.meters}
        movingMs={active.movingMs}
        notice={notice || null}
        isBusy={isBusy}
        onPause={() => run('Could not pause', pauseRecording)}
        onResume={() => run(state === 'paused' ? 'Could not resume' : 'Could not continue', resumeRecording)}
        onFinish={handleFinish}
        onDiscard={handleDiscard}
      />
    );
  }

  return (
    <Screen edges={SCROLL_EDGES}>
      {/* The number pad has no Done key, so dragging or tapping elsewhere closes it */}
      <PageScroll
        ref={scroller}
        contentContainerStyle={{ paddingBottom: insets.bottom + 40 }}
        keyboardShouldPersistTaps="handled"
        keyboardDismissMode={DISMISS_KEYBOARD}
        automaticallyAdjustKeyboardInsets
      >
        <PeopleHeader word="record" definition="a hike" />
        <View style={styles.content}>
          {finished && (
            <>
              <Text style={styles.listTitle} accessibilityRole="header">just finished</Text>
              {pastCard(finished)}
            </>
          )}
          <View style={styles.card}>
            {guide && (
              <>
                <Text style={styles.cardTitle} accessibilityRole="header">{guide.name}</Text>
                <Text style={styles.sub}>You'll see the trail and where you are on it.</Text>
              </>
            )}
            <Text style={styles.cardTitle} accessibilityRole="header">How much detail?</Text>
            {PRESET_IDS.map((id) => (
              <TouchableOpacity
                key={id}
                style={[styles.preset, preset === id && styles.presetSelected]}
                onPress={() => setPreset(id)}
                accessibilityRole="radio"
                accessibilityState={{ checked: preset === id }}
              >
                <Text style={styles.presetName}>{PRESETS[id].name}</Text>
                <Text style={styles.sub}>{PRESETS[id].summary}</Text>
              </TouchableOpacity>
            ))}
            <Button
              big
              label={guide ? 'Start hike' : 'Start recording'}
              disabled={isBusy}
              onPress={() =>
                run('Could not start', async () => {
                  await startRecording(preset, parsePct(startPct), guide ? JSON.stringify(guide) : undefined);
                  setGuide(null);
                  setStartPct('');
                })
              }
            />
            {guide && <Link label="Record without a trail" disabled={isBusy} onPress={() => setGuide(null)} />}
            <Text style={styles.sub}>
              Keeps recording with the {DEVICE} locked or another app open. No signal or account needed: the track is saved on this {DEVICE}.
            </Text>
            <BatteryTest {...battery}>
              <PctInput label="Battery % now, from the status bar" value={startPct} onChangeText={setStartPct} />
            </BatteryTest>
          </View>
          {isBusy && <ActivityIndicator color={Colors.primary} />}

          {past.some((s) => s !== finished) && <Text style={styles.listTitle} accessibilityRole="header">on this {DEVICE}</Text>}
          {past.filter((s) => s !== finished).map(pastCard)}

          {deleted.length > 0 && <Text style={styles.listTitle} accessibilityRole="header">recently deleted</Text>}
          {deleted.map((s) => (
            <View key={s.id} style={styles.card}>
              <Text style={styles.cardTitle}>{startText(s)}</Text>
              <Text style={styles.sub}>
                {formatMiles(s.meters)} · {daysLeftText(s.deletedAt!)}
              </Text>
              <View style={styles.row}>
                <Button
                  label="Bring back"
                  variant="quiet"
                  disabled={isBusy}
                  onPress={() => {
                    getStore().setDeleted(s.id, null);
                    refresh();
                  }}
                />
                <Button label="Delete for good" variant="quiet" disabled={isBusy} onPress={() => handleRemove(s)} />
              </View>
            </View>
          ))}
        </View>
      </PageScroll>

      {trimming && (
        <TrimSheet
          points={trimming.points}
          from={trimming.from}
          to={trimming.to}
          isTrimmed={trimming.session.trimFrom !== null || trimming.session.trimTo !== null}
          onCancel={() => setTrimming(null)}
          onSave={(from, to) => {
            getStore().setTrim(trimming.session.id, from, to);
            setTrimming(null);
            refresh();
          }}
        />
      )}
    </Screen>
  );
}

function Stats({ time, meters, total }: { time: number; meters: number; total: number }) {
  const stats = [
    { label: 'Hiking time', value: formatElapsed(time) },
    { label: 'Distance', value: meters > 0 ? formatMiles(meters) : '0.0 mi' },
    { label: 'Start to end', value: formatElapsed(total) },
  ];
  return (
    <View style={styles.row}>
      {stats.map((stat) => (
        <View key={stat.label} style={styles.fill} accessible accessibilityLabel={`${stat.label}: ${stat.value}`}>
          <Text style={styles.statLabel}>{stat.label}</Text>
          <Text style={styles.statValue}>{stat.value}</Text>
        </View>
      ))}
    </View>
  );
}

function Notice({ text }: { text: string | null }) {
  if (!text) return null;
  return <Text style={styles.notice} aria-live="polite">{text}</Text>;
}

type BatteryProps = { isOpen: boolean; onToggle: () => void };

/** Fields for BATTERY_TEST.md, out of the way of everyone else. */
function BatteryTest({ isOpen, onToggle, children }: BatteryProps & { children: React.ReactNode }) {
  const { user } = useAuth();
  // A developer's tool
  if (!user?.isAdmin) return null;
  return (
    <View>
      <TouchableOpacity style={styles.disclosure} onPress={onToggle} accessibilityRole="button" accessibilityState={{ expanded: isOpen }}>
        <Text style={styles.sub}>Battery test</Text>
        <Ionicons name={isOpen ? 'chevron-up' : 'chevron-down'} size={16} color={Colors.textSecondary} />
      </TouchableOpacity>
      {isOpen && children}
    </View>
  );
}

function driveQuestion({ until, from }: Drive): string {
  const when = [until !== null && `until ${clock(until)}`, from !== null && `from ${clock(from)}`].filter(Boolean).join(' and ');
  return `It looks like you drove ${when}. Trim the drive?`;
}

/** Writing the review needs no connection. The trail's name is known if one was followed. */
function reviewRecording(sessionId: number) {
  const guide = getStore().guide(sessionId);
  const name = guide ? JSON.parse(guide).name : '';
  router.push(`/ranking?recording=${sessionId}&name=${encodeURIComponent(name)}`);
}

function PastRecording(props: {
  session: Recording;
  result?: Added;
  userId: string | null;
  disabled: boolean;
  isAdding: boolean;
  /** Why it was not added, when trying again wouldn't help. */
  addError?: string;
  battery: BatteryProps;
  onAdd: () => void;
  onCancelAdd: () => void;
  /** A review of this recording is waiting for it to be sent. */
  hasReview: boolean;
  onSettled: (hike: OffTrail, routeId?: number | null) => void;
  onTrim: (from: number | null, to: number | null) => void;
  onApplyTrim: (from: number | null, to: number | null) => void;
  onKeepAll: () => void;
  onEndPct: (pct: number | null) => void;
  onExport: () => void;
  onDelete: () => void;
}) {
  const { session, result, userId } = props;
  const [endPct, setEndPct] = useState(session.endPct?.toString() ?? '');
  const isAdded = userId !== null && session.addedBy === userId;
  const isTrimmed = session.trimFrom !== null || session.trimTo !== null;
  const { routeId, drive } = session;

  return (
    <View style={styles.card}>
      <Text style={styles.cardTitle}>
        {startText(session)}
      </Text>
      <Stats time={session.hikingMs} meters={session.meters} total={totalMs(session, Date.now())} />
      {session.movingMs > 0 && <Text style={styles.sub}>Moving for {formatElapsed(session.movingMs)}</Text>}
      <Notice text={statusText(session, 'finished', Date.now())} />
      {isTrimmed && <Text style={styles.sub}>Trimmed. The full track is still on this {DEVICE}.</Text>}

      {drive && (
        <View style={styles.suggestion}>
          <Text style={styles.notice}>{driveQuestion(drive)}</Text>
          <View style={styles.row}>
            <Button label="Trim" disabled={props.disabled} onPress={() => props.onApplyTrim(drive.until, drive.from)} />
            <Button variant="quiet" label="Adjust" disabled={props.disabled} onPress={() => props.onTrim(drive.until, drive.from)} />
            <Button variant="quiet" label="Keep all" disabled={props.disabled} onPress={props.onKeepAll} />
          </View>
        </View>
      )}
      {!drive && session.addedAt === null && session.points > 2 && (
        <Button variant="quiet" label="Trim" disabled={props.disabled} onPress={() => props.onTrim(session.trimFrom, session.trimTo)} />
      )}

      {isAdded ? (
        <>
          <Text style={styles.added}>
            {result?.updated ? 'Your hike now has this track.' : result?.alreadyLogged ? 'Already in your hikes.' : 'Added to your hikes.'}
            {result?.trailName && result.offTrail.length === 0 ? ` It matched ${result.trailName}.` : ''}
            {routeId === null ? " It didn't match a whole trail, so it needs sorting." : ''}
          </Text>
          {result?.offTrail.map((hike) => (
            <OffTrailNote key={hike.activity_id} hike={hike} onSettled={(routeId) => props.onSettled(hike, routeId)} />
          ))}
          {routeId === null ? (
            <Button label="Sort it out" onPress={() => router.dismissTo('/dashboard?view=mylist')} />
          ) : result && !result.alreadyLogged ? (
            <Button label="Rank it" onPress={() => router.push(`/ranking?fixed_id=${routeId}&activity_id=${result.activityId ?? ''}&logged=1`)} />
          ) : (
            <Button label="View trail" onPress={() => router.push(`/route/${routeId}`)} />
          )}
        </>
      ) : session.meters === 0 ? (
        <Text style={styles.sub}>No distance was recorded, so there is no hike to add.</Text>
      ) : userId === null ? (
        <>
          <Text style={styles.sub}>Sign in to add this to your hikes. The recording stays on this {DEVICE}.</Text>
          <Button label="Sign in" onPress={() => router.push('/auth/email')} />
        </>
      ) : props.isAdding ? (
        <Text style={styles.sub}>Adding your hike...</Text>
      ) : session.queuedBy === userId ? (
        <>
          <Text style={styles.sub}>Waiting for a connection. Ometto adds it by itself the next time it can, with the app open.</Text>
          <Button variant="quiet" label="Don't add it" disabled={props.disabled} onPress={props.onCancelAdd} />
        </>
      ) : (
        <>
          {props.addError && <Text style={styles.error}>Not added: {props.addError} The recording is still on this {DEVICE}.</Text>}
          <Button label="Add to my hikes" disabled={props.disabled} onPress={props.onAdd} />
        </>
      )}
      {session.addedAt === null && userId !== null && session.meters > 0 && (
        <>
          {props.hasReview && <Text style={styles.added}>Your review is saved, and is sent after the hike.</Text>}
          <Button variant="quiet" label={props.hasReview ? 'Change your review' : 'Review it now'} disabled={props.disabled} onPress={() => reviewRecording(session.id)} />
        </>
      )}
      {session.addedAt !== null && <Text style={styles.sub}>It can't be trimmed any more: Ometto already has this hike as it was added.</Text>}

      <View style={styles.row}>
        <Button label="Export" variant="quiet" disabled={props.disabled} onPress={props.onExport} />
        <Button label="Delete" variant="quiet" disabled={props.disabled} onPress={props.onDelete} />
      </View>
      <BatteryTest {...props.battery}>
        <Text style={styles.sub}>
          {PRESETS[session.preset as PresetId]?.name ?? session.preset} · {session.points} points
          {session.startPct === null ? '' : ` · started at ${session.startPct}%`}
        </Text>
        <PctInput
          label="Battery % at the end, from the status bar"
          value={endPct}
          onChangeText={(text) => {
            setEndPct(text);
            props.onEndPct(parsePct(text));
          }}
        />
      </BatteryTest>
    </View>
  );
}

function PctInput({ label, value, onChangeText }: { label: string; value: string; onChangeText: (text: string) => void }) {
  const { focusStyle, focusProps } = useFocusBorder();
  const isInvalid = value.trim() !== '' && parsePct(value) === null;
  return (
    <View style={styles.pct}>
      <Text style={[styles.sub, styles.fill]}>{label}</Text>
      <TextInput
        style={[styles.input, focusStyle, isInvalid && styles.inputInvalid]}
        {...focusProps}
        selectTextOnFocus
        value={value}
        onChangeText={onChangeText}
        keyboardType="number-pad"
        maxLength={3}
        placeholder="%"
        placeholderTextColor={Colors.textSecondary}
        accessibilityLabel={label}
      />
    </View>
  );
}

/** 'finish' ends a hike, so it looks like neither Start nor Pause. */
function Button(props: { label: string; onPress: () => void; disabled?: boolean; variant?: 'quiet' | 'finish'; big?: boolean }) {
  return (
    <TouchableOpacity
      style={[
        styles.button,
        props.big && styles.buttonBig,
        props.variant === 'quiet' && styles.buttonQuiet,
        props.variant === 'finish' && styles.buttonFinish,
        props.disabled && styles.disabled,
      ]}
      onPress={props.onPress}
      disabled={props.disabled}
      accessibilityRole="button"
    >
      <Text
        style={[
          styles.buttonText,
          props.big && styles.buttonTextBig,
          props.variant === 'quiet' && styles.buttonTextQuiet,
          props.variant === 'finish' && styles.buttonTextFinish,
        ]}
      >
        {props.label}
      </Text>
    </TouchableOpacity>
  );
}

function Link({ label, onPress, disabled }: { label: string; onPress: () => void; disabled?: boolean }) {
  return (
    <TouchableOpacity style={styles.link} onPress={onPress} disabled={disabled} accessibilityRole="button">
      <Text style={styles.linkText}>{label}</Text>
    </TouchableOpacity>
  );
}

const styles = StyleSheet.create({
  fill: { flex: 1 },
  content: { paddingHorizontal: Spacing.screen, gap: Spacing.gap },
  card: { backgroundColor: Colors.surface, borderColor: Colors.border, borderWidth: 1, borderRadius: Radius.card, padding: Spacing.card, gap: 12 },
  cardWarning: { borderColor: Colors.error },
  cardTitle: { color: Colors.text, fontSize: 18, fontWeight: '700' },
  listTitle: { color: Colors.text, fontSize: 24, fontWeight: '300', letterSpacing: -0.5, marginTop: Spacing.section - Spacing.gap },
  statLabel: { color: Colors.textSecondary, fontSize: 12 },
  statValue: { color: Colors.text, fontSize: 20, fontWeight: '700' },
  sub: { color: Colors.textSecondary, fontSize: 14, lineHeight: 20 },
  notice: { color: Colors.text, fontSize: 14, lineHeight: 20 },
  added: { color: Colors.primary, fontSize: 14, lineHeight: 20 },
  error: { color: Colors.error, fontSize: 14, lineHeight: 20 },
  suggestion: { borderWidth: 1, borderColor: Colors.primary, borderRadius: Radius.control, padding: 12, gap: 12 },
  preset: { borderColor: Colors.border, borderWidth: 1, borderRadius: Radius.control, padding: 12, gap: 2 },
  presetSelected: { borderColor: Colors.primary, backgroundColor: Colors.surfaceSecondary },
  presetName: { color: Colors.text, fontSize: 16, fontWeight: '600' },
  disclosure: { flexDirection: 'row', alignItems: 'center', gap: 6, minHeight: 44, alignSelf: 'flex-start' },
  link: { minHeight: 44, alignItems: 'center', justifyContent: 'center' },
  linkText: { color: Colors.textSecondary, fontSize: 14, textDecorationLine: 'underline' },
  pct: { flexDirection: 'row', alignItems: 'center', gap: 12 },
  input: { color: Colors.text, borderColor: Colors.border, borderWidth: 1, borderRadius: Radius.control, width: 72, height: 44, textAlign: 'center', fontSize: 16 },
  inputInvalid: { borderColor: Colors.error, color: Colors.error },
  row: { flexDirection: 'row', gap: 12 },
  button: { flexGrow: 1, minHeight: 48, borderRadius: Radius.control, backgroundColor: Colors.primary, alignItems: 'center', justifyContent: 'center', paddingHorizontal: 12 },
  buttonBig: { minHeight: 64 },
  buttonQuiet: { backgroundColor: Colors.surfaceSecondary },
  buttonFinish: { backgroundColor: 'transparent', borderWidth: 1, borderColor: Colors.error, marginTop: 12 },
  disabled: { opacity: 0.5 },
  buttonText: { color: Colors.onPrimary, fontSize: 16, fontWeight: '700', textAlign: 'center' },
  buttonTextBig: { fontSize: 20 },
  buttonTextQuiet: { color: Colors.text },
  buttonTextFinish: { color: Colors.error },
});
