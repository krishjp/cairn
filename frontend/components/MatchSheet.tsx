import React, { useState } from 'react';
import { StyleSheet, Text, TouchableOpacity, View } from 'react-native';
import { Ionicons } from '@expo/vector-icons';
import { Colors } from '../constants/Colors';
import { useMatchActivity } from '../hooks/useMatchActivity';
import { useOneAtATime } from '../hooks/useOneAtATime';
import { usePartRoute } from '../hooks/usePartRoute';
import { useTrailSearch } from '../hooks/useTrailSearch';
import { formatMiles } from '../lib/format';
import { hasParts, onTrail, Part, Suggestion, TrailSummary } from '../lib/sections';
import { HikedTrails } from './HikedTrails';
import { LoadError } from './LoadError';
import { PartPicker } from './PartPicker';
import { SearchField } from './People';
import { Sheet, SheetButton, sheetStyles } from './Sheet';
import { TrailFacts } from './TrailFacts';
import { Spacing } from '../constants/Layout';

interface Props {
  /** The recorded hike to match, or null while the sheet is closed. */
  activity: { id: string; name: string; suggestion?: Suggestion | null } | null;
  onClose: () => void;
}

/** Finds the trail a recorded hike belongs to, starting from Cairn's suggestion when it has one. */
export function MatchSheet({ activity, onClose }: Props) {
  return activity && <Match key={activity.id} activity={activity} onClose={onClose} />;
}

type Step = 'suggestion' | 'search' | 'list' | 'range';

function Match({ activity, onClose }: Props & { activity: NonNullable<Props['activity']> }) {
  const suggestion = activity.suggestion ?? null;
  const { acceptSection, matchTo, chooseTrails } = useMatchActivity();
  const getPartRoute = usePartRoute();
  const { isBusy, run } = useOneAtATime();
  const search = useTrailSearch();
  const [step, setStep] = useState<Step>(suggestion ? 'suggestion' : 'search');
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

  if (step === 'suggestion' && suggestion) {
    return (
      <Sheet visible title={suggestion.is_whole ? 'found a trail' : 'part of a trail'} onClose={onClose}>
        <Text style={styles.suggestion}>
          Looks like <Text style={styles.strong}>{suggestion.name}</Text>{onTrail(suggestion)}
        </Text>
        <Text style={sheetStyles.sub}>
          {suggestion.is_whole
            ? `You hiked all ${formatMiles(suggestion.trail.length_m)} of it.`
            : `${formatMiles(suggestion.end_m - suggestion.start_m)} of ${formatMiles(suggestion.trail.length_m)}`}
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

  return (
    <Sheet visible title="find the trail" onClose={onClose} onBack={suggestion ? () => goTo('suggestion') : undefined}>
      <HikedTrails
        activityId={activity.id}
        disabled={isBusy}
        onChoose={(ids) => submit(() => chooseTrails(activity.id, ids))}
        onLoaded={setHasTrails}
      />
      {error && <Text style={sheetStyles.error}>{error}</Text>}
      <Text style={sheetStyles.sub}>
        {hasTrails === false ? "This track isn't on a trail we know. Search for the one you hiked:" : 'Or search for another trail:'}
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
  empty: { textAlign: 'center', color: Colors.textSecondary, marginVertical: 20, fontStyle: 'italic' },
});
