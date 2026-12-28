import React, { useState } from 'react';
import { StyleSheet, Text, TouchableOpacity, View } from 'react-native';
import { Ionicons } from '@expo/vector-icons';
import { Colors } from '../constants/Colors';
import { useMatchActivity } from '../hooks/useMatchActivity';
import { useOneAtATime } from '../hooks/useOneAtATime';
import { usePartRoute } from '../hooks/usePartRoute';
import { useTrailSearch } from '../hooks/useTrailSearch';
import { hasParts, hikedLength, lineLength, onTrail, Part, RouteProposal, Suggestion, TrailSummary } from '../lib/sections';
import { HikedTrails } from './HikedTrails';
import { LoadError } from './LoadError';
import { NameRoute } from './NameRoute';
import { PartPicker } from './PartPicker';
import { SearchField } from './People';
import { Sheet, SheetButton, sheetStyles } from './Sheet';
import { TrailFacts } from './TrailFacts';
import { Spacing } from '../constants/Layout';

interface Props {
  /** The recorded hike to match, or null while the sheet is closed. */
  activity: {
    id: string;
    name: string;
    source?: string;
    suggestion?: Suggestion | null;
    proposal?: RouteProposal | null;
    /** Leaves out the trails the recording went along, as for a hike that is on several of them. */
    isSearchOnly?: boolean;
  } | null;
  onClose: () => void;
  /** Before it closes, once the hike is on a trail. */
  onMatched?: () => void;
}

/** Finds the trail a recorded hike belongs to, starting from Ometto's suggestion when it has one. */
export function MatchSheet({ activity, ...props }: Props) {
  return activity && <Match key={activity.id} activity={activity} {...props} />;
}

type Step = 'unmatched' | 'suggestion' | 'search' | 'list' | 'range' | 'name';

function Match({ activity, onClose, onMatched }: Props & { activity: NonNullable<Props['activity']> }) {
  const suggestion = activity.suggestion ?? null;
  const { acceptSection, matchTo, chooseTrails, proposeRoute, withdrawRoute } = useMatchActivity();
  const getPartRoute = usePartRoute();
  const { isBusy, run } = useOneAtATime();
  const search = useTrailSearch();
  // Strava doesn't let others see what comes from it
  const canName = activity.source === 'gpx';
  // With no one trail to suggest, say so first, and offer both ways on
  const first: Step = suggestion ? 'suggestion' : canName && !activity.isSearchOnly ? 'unmatched' : 'search';
  const [step, setStep] = useState<Step>(activity.proposal?.status === 'pending' ? 'name' : first);
  // The trail whose parts are being chosen from: the suggested one, or one found by searching
  const [trail, setTrail] = useState<TrailSummary | null>(suggestion?.trail ?? null);
  const [error, setError] = useState<string | null>(null);
  // Not known until the trails on this hike have loaded
  const [hasTrails, setHasTrails] = useState<boolean | null>(null);
  const isSuggestedTrail = suggestion !== null && trail?.id === suggestion.trail.id;

  const submit = (action: () => Promise<void>) =>
    run(async () => {
      setError(null);
      try {
        await action();
        onMatched?.();
        onClose();
      } catch (e: any) {
        setError(e.message);
      }
    });

  const pickPart = (part: Part) =>
    submit(async () => {
      if (!trail) return;
      if (isSuggestedTrail && !('id' in part)) await acceptSection(activity.id, part);
      else await matchTo(activity.id, await getPartRoute(trail.id, part));
    });

  const goTo = (next: Step) => {
    setError(null);
    setStep(next);
  };

  if (step === 'unmatched') {
    return (
      <Sheet visible title="no matching trail" onClose={onClose}>
        <Text style={styles.suggestion}>This hike doesn't match any one trail we know.</Text>
        <Text style={sheetStyles.sub}>Pick the trails you hiked, or add it as a new route.</Text>
        <SheetButton label="Select trails" onPress={() => goTo('search')} />
        <SheetButton quiet label="Create a new route" onPress={() => goTo('name')} />
      </Sheet>
    );
  }

  if (step === 'suggestion' && suggestion) {
    return (
      <Sheet visible title={suggestion.is_whole ? 'found a trail' : 'part of a trail'} onClose={onClose}>
        <Text style={styles.suggestion}>
          Looks like <Text style={styles.strong}>{suggestion.name}</Text>{onTrail(suggestion)}
        </Text>
        <Text style={sheetStyles.sub}>
          {suggestion.is_whole
            ? `You hiked all of it, ${lineLength(suggestion.trail)}.`
            : hikedLength(suggestion)}
        </Text>
        {error && <Text style={sheetStyles.error}>{error}</Text>}
        <SheetButton label="Yes, rank it" onPress={() => submit(() => acceptSection(activity.id))} disabled={isBusy} />
        <SheetButton
          quiet
          label={suggestion.is_whole ? 'Choose part of it' : 'Change start or end'}
          onPress={() => {
            setTrail(suggestion.trail);
            goTo('range');
          }}
          disabled={isBusy}
        />
        <SheetButton quiet label="No, show other trails" onPress={() => goTo('search')} disabled={isBusy} />
      </Sheet>
    );
  }

  if ((step === 'list' || step === 'range') && trail) {
    const backTo = step === 'range' ? (isSuggestedTrail ? 'suggestion' : 'list') : 'search';
    return (
      <Sheet visible title="Which part?" onClose={onClose} onBack={() => goTo(backTo)}>
        {error && <Text style={sheetStyles.error}>{error}</Text>}
        <PartPicker
          trail={trail}
          view={step}
          onChooseRange={() => goTo('range')}
          initial={isSuggestedTrail && suggestion ? suggestion : undefined}
          onPick={pickPart}
          disabled={isBusy}
        />
      </Sheet>
    );
  }

  if (step === 'name') {
    return (
      <Sheet visible title="name your route" onClose={onClose} onBack={() => goTo(first === 'unmatched' ? first : 'search')}>
        {error && <Text style={sheetStyles.error} accessibilityRole="alert">{error}</Text>}
        <NameRoute
          activityId={activity.id}
          proposal={activity.proposal ?? null}
          disabled={isBusy}
          onSend={(name, estimateId) => submit(() => proposeRoute(activity.id, name, estimateId))}
          onWithdraw={() => submit(() => withdrawRoute(activity.id))}
        />
      </Sheet>
    );
  }

  return (
    <Sheet visible title="find the trail" onClose={onClose} onBack={first === 'search' ? undefined : () => goTo(first)}>
      {!activity.isSearchOnly && (
        <HikedTrails
          activityId={activity.id}
          disabled={isBusy}
          onChoose={(ids) => submit(() => chooseTrails(activity.id, ids))}
          onLoaded={setHasTrails}
        />
      )}
      {error && <Text style={sheetStyles.error}>{error}</Text>}
      {hasTrails === false && (
        <>
          <Text style={sheetStyles.sub}>This track isn't on a trail we know.</Text>
          {canName && <SheetButton label="Name this route" onPress={() => goTo('name')} disabled={isBusy} />}
        </>
      )}
      <Text style={[sheetStyles.sub, styles.searchHint]}>
        {activity.isSearchOnly || (hasTrails === false && !canName) ? 'Search for the one you hiked:' : 'Or search for another trail:'}
      </Text>
      <View style={styles.search}>
        <SearchField
          placeholder="search trail database..."
          value={search.query}
          onChangeText={search.search}
          isSearching={search.isSearching}
        />
      </View>
      {search.results.map((result) => (
        <TouchableOpacity
          key={result.id}
          style={styles.result}
          onPress={() => {
            if (hasParts(result)) {
              setTrail(result);
              goTo('list');
            } else {
              submit(() => matchTo(activity.id, result.id));
            }
          }}
          disabled={isBusy}
          accessibilityRole="button"
        >
          <View style={styles.resultText}>
            <Text style={styles.resultName}>{result.name}</Text>
            <TrailFacts trail={result} />
          </View>
          <Ionicons name="chevron-forward" size={18} color={Colors.primary} />
        </TouchableOpacity>
      ))}
      {search.hasError && <LoadError message="Couldn't search trails." onRetry={() => search.search(search.query)} />}
      {search.hasNoResults && <Text style={styles.empty}>No trails found matching "{search.query}"</Text>}
      {hasTrails && canName && (
        <View style={styles.nameIt}>
          <SheetButton quiet label="None of these: name my route" onPress={() => goTo('name')} disabled={isBusy} />
        </View>
      )}
    </Sheet>
  );
}

const styles = StyleSheet.create({
  suggestion: { fontSize: 18, lineHeight: 26, color: Colors.textSecondary, fontWeight: '300', marginVertical: 8 },
  strong: { color: Colors.text, fontWeight: '600' },
  // The shared field has the margins of a page
  search: { marginHorizontal: -Spacing.screen, marginBottom: -8 },
  result: { flexDirection: 'row', alignItems: 'center', gap: 12, minHeight: 52, paddingVertical: 10, borderBottomWidth: 1, borderBottomColor: Colors.border },
  resultText: { flex: 1, minWidth: 0 },
  resultName: { fontSize: 16, color: Colors.text },
  searchHint: { marginTop: 12 },
  nameIt: { marginTop: 20 },
  empty: { textAlign: 'center', color: Colors.textSecondary, marginVertical: 20, fontStyle: 'italic' },
});
