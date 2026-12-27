import React from 'react';
import { StyleSheet, Text, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { PageScroll } from './PageScroll';
import { PeopleHeader } from './People';
import { SCROLL_EDGES, Screen } from './Screen';
import { Colors } from '../constants/Colors';
import { Spacing } from '../constants/Layout';
import { LEGAL_UPDATED } from '../constants/Legal';
import { usePageTitle } from '../hooks/usePageTitle';

export interface LegalSection {
  title: string;
  paragraphs: string[];
}

interface Props {
  word: string;
  definition: string;
  title: string;
  sections: LegalSection[];
}

/** The privacy policy and the terms. Open to everyone, signed in or not: app stores link to them. */
export function LegalPage({ word, definition, title, sections }: Props) {
  const insets = useSafeAreaInsets();
  usePageTitle(title);

  return (
    <Screen edges={SCROLL_EDGES}>
      <PageScroll contentContainerStyle={{ paddingBottom: insets.bottom + 24 }}>
        <PeopleHeader word={word} definition={definition} />
        <View style={styles.body}>
          <Text style={styles.text}>Last updated {LEGAL_UPDATED}</Text>
          {sections.map((section) => (
            <View key={section.title} style={styles.section}>
              <Text style={styles.title} accessibilityRole="header">{section.title}</Text>
              {section.paragraphs.map((paragraph) => (
                <Text key={paragraph} style={styles.text}>{paragraph}</Text>
              ))}
            </View>
          ))}
        </View>
      </PageScroll>
    </Screen>
  );
}

const styles = StyleSheet.create({
  body: { paddingHorizontal: Spacing.screen, gap: 24 },
  section: { gap: 8 },
  title: { fontSize: 17, fontWeight: '600', color: Colors.text },
  text: { fontSize: 14, lineHeight: 20, color: Colors.textSecondary },
});
