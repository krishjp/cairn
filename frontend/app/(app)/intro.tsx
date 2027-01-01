import React, { useState } from 'react';
import { Platform, StyleSheet, Text, TouchableOpacity, View } from 'react-native';
import { PageScroll } from '../../components/PageScroll';
import { router, useLocalSearchParams } from 'expo-router';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { Ionicons } from '@expo/vector-icons';
import { OmettoLogo } from '../../components/OmettoLogo';
import { SCROLL_EDGES, Screen } from '../../components/Screen';
import { Colors } from '../../constants/Colors';
import { HEADING_SCALE, Radius, Spacing } from '../../constants/Layout';
import { usePageTitle } from '../../hooks/usePageTitle';
import { DEVICE } from '../../lib/device';

type Icon = React.ComponentProps<typeof Ionicons>['name'];

const IS_APP = Platform.OS !== 'web';

const PAGES: { word: string; part: string; definition: string; points: [Icon, string][] }[] = [
  {
    word: 'ometto',
    part: 'noun',
    definition: 'A stack of stones that marks the way. Here, the trails you have hiked, in the order you liked them.',
    points: [
      ['search', 'Search for a trail to see its map, climb and scores.'],
      ['bookmark-outline', 'Bookmark the ones you want to hike.'],
    ],
  },
  {
    word: 'log',
    part: 'verb',
    definition: 'Add the hikes you have done.',
    points: [
      ['cloud-upload-outline', 'Upload a GPX file from your watch or another app.'],
      ...(IS_APP ? [['radio-button-on', `Or tap Record to follow a hike with your ${DEVICE}.`] as [Icon, string]] : []),
      ['add-circle-outline', "No file? Find the trail and tap Log hike."],
      ['git-branch-outline', "If a file matches no trail, pick the trails you hiked or name a new route."],
    ],
  },
  {
    word: 'rank',
    part: 'verb',
    definition: 'Say how much you liked a hike, then compare it with your others. Ometto works out the score.',
    points: [
      ['swap-vertical', 'Rank a trail again whenever you change your mind.'],
      ['eye-outline', 'Your own scores show once you have ranked 5 trails.'],
    ],
  },
  {
    word: 'circle',
    part: 'noun',
    definition: 'The hikers you follow.',
    points: [
      ['people-outline', 'Find friends from your profile menu.'],
      ['newspaper-outline', 'Your feed shows what they have ranked.'],
      ['lock-closed-outline', 'Choose who sees each ranking, or make your account private in settings.'],
    ],
  },
];

/** A few pages on how Ometto works: shown to a new account, and from settings. */
export default function IntroScreen() {
  const insets = useSafeAreaInsets();
  usePageTitle('How Ometto works');
  // Set when it follows sign-up, where there is no page to go back to
  const { isNew } = useLocalSearchParams<{ isNew?: string }>();
  const [index, setIndex] = useState(0);
  const page = PAGES[index];
  const isLast = index === PAGES.length - 1;

  const leave = () => (!isNew && router.canGoBack() ? router.back() : router.replace('/dashboard'));

  return (
    <Screen edges={SCROLL_EDGES}>
      <View style={styles.top}>
        <OmettoLogo size={32} color={Colors.primary} />
        <TouchableOpacity style={styles.skip} onPress={leave} accessibilityRole="button">
          <Text style={styles.quiet}>{isNew ? 'Skip' : 'Close'}</Text>
        </TouchableOpacity>
      </View>
      {/* Keyed, so each page starts at its top */}
      <PageScroll key={index} contentContainerStyle={styles.content}>
        <Text style={styles.word} accessibilityRole="header" maxFontSizeMultiplier={HEADING_SCALE}>{page.word}</Text>
        <Text style={styles.part}>{page.part}</Text>
        <Text style={styles.definition}>{page.definition}</Text>
        {page.points.map(([icon, text]) => (
          <View key={icon} style={styles.point}>
            <Ionicons name={icon} size={22} color={Colors.primary} aria-hidden />
            <Text style={styles.pointText}>{text}</Text>
          </View>
        ))}
      </PageScroll>
      <View style={[styles.footer, { paddingBottom: insets.bottom + 16 }]}>
        <View style={styles.dots} accessibilityLabel={`Page ${index + 1} of ${PAGES.length}`} accessible>
          {PAGES.map((each, at) => (
            <View key={each.word} style={[styles.dot, at === index && styles.dotOn]} />
          ))}
        </View>
        <TouchableOpacity style={styles.button} onPress={() => (isLast ? leave() : setIndex(index + 1))} accessibilityRole="button">
          <Text style={styles.buttonText}>{isLast ? (isNew ? 'Start exploring' : 'Done') : 'Next'}</Text>
        </TouchableOpacity>
        <TouchableOpacity
          style={[styles.back, index === 0 && styles.hidden]}
          onPress={() => setIndex(index - 1)}
          disabled={index === 0}
          accessibilityRole="button"
        >
          <Text style={styles.quiet}>Back</Text>
        </TouchableOpacity>
      </View>
    </Screen>
  );
}

const styles = StyleSheet.create({
  top: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', paddingHorizontal: Spacing.screen },
  skip: { minHeight: 44, minWidth: 44, justifyContent: 'center', alignItems: 'flex-end' },
  quiet: { color: Colors.primary, fontSize: 14, fontWeight: '600' },
  content: { paddingHorizontal: Spacing.screen, paddingTop: 32, paddingBottom: 24 },
  word: { fontSize: 48, fontWeight: '300', color: Colors.text, letterSpacing: -1 },
  part: { fontSize: 14, color: Colors.primary, fontStyle: 'italic', marginTop: 4 },
  definition: { fontSize: 18, lineHeight: 26, color: Colors.textSecondary, fontWeight: '300', marginTop: 12, marginBottom: 28 },
  point: { flexDirection: 'row', gap: 14, marginBottom: 18 },
  pointText: { flex: 1, fontSize: 16, lineHeight: 22, color: Colors.text },
  footer: { paddingHorizontal: Spacing.screen, gap: 12 },
  dots: { flexDirection: 'row', justifyContent: 'center', gap: 8 },
  dot: { width: 8, height: 8, borderRadius: 4, backgroundColor: Colors.border },
  dotOn: { backgroundColor: Colors.primary },
  button: { height: 56, borderRadius: Radius.control, backgroundColor: Colors.primary, alignItems: 'center', justifyContent: 'center' },
  buttonText: { color: Colors.onPrimary, fontSize: 16, fontWeight: '600' },
  back: { minHeight: 44, justifyContent: 'center', alignItems: 'center' },
  hidden: { opacity: 0 },
});
