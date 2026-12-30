import React, { useCallback, useEffect, useState } from 'react';
import { Linking, StyleSheet, Text, TouchableOpacity, View } from 'react-native';
import { PageScroll } from '../../components/PageScroll';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { LoadError } from '../../components/LoadError';
import { PeopleHeader } from '../../components/People';
import { SCROLL_EDGES, Screen } from '../../components/Screen';
import { Colors } from '../../constants/Colors';
import { Spacing } from '../../constants/Layout';
import { useAuth } from '../../context/AuthContext';
import { usePageTitle } from '../../hooks/usePageTitle';
import { useReloadWhenBack } from '../../hooks/useReloadWhenBack';

interface Article {
  url: string;
  trails: string[];
}

const OSM = 'https://www.openstreetmap.org/copyright';

/** Each source, what it gives, and the licence or credit page to open. */
const SOURCES: { name: string; text: string; links: [string, string][] }[] = [
  {
    name: 'OpenStreetMap',
    text: 'Trail data © OpenStreetMap contributors, under the Open Database License.',
    links: [['About the data', OSM], ['Licence', 'https://opendatacommons.org/licenses/odbl/1-0/']],
  },
  {
    name: 'OpenStreetMap GPS traces',
    text: 'Activity on the Explore map is drawn from GPS tracks that people have shared with OpenStreetMap.',
    links: [['Public GPS traces', 'https://www.openstreetmap.org/traces']],
  },
  {
    name: 'GeoNames',
    text: 'Towns in search, under CC BY 4.0.',
    links: [['GeoNames', 'https://www.geonames.org'], ['Licence', 'https://creativecommons.org/licenses/by/4.0/']],
  },
  {
    name: 'OpenFreeMap and OpenMapTiles',
    text: 'Background maps: OpenFreeMap © OpenMapTiles, with data from OpenStreetMap.',
    links: [['OpenFreeMap', 'https://openfreemap.org'], ['OpenMapTiles', 'https://www.openmaptiles.org/']],
  },
  {
    name: 'U.S. Geological Survey',
    text: 'Map services and data available from U.S. Geological Survey, National Geospatial Program. Climbs and elevation charts use its heights, and Explore its satellite and topographic maps.',
    links: [['USGS', 'https://www.usgs.gov']],
  },
  {
    name: 'Terrain Tiles',
    text: 'Hill shading from the open Terrain Tiles dataset, including USGS 3DEP, SRTM and GMTED2010.',
    links: [['Full terrain credits', 'https://github.com/tilezen/joerd/blob/master/docs/attribution.md']],
  },
  {
    name: 'National Park Service',
    text: 'Park closures. Each notice on a trail links to where it came from.',
    links: [['NPS', 'https://www.nps.gov']],
  },
  {
    name: 'Wikimedia Commons and Wikidata',
    text: "Trail photos. Each photo's author and licence are shown with it in the full photo view.",
    links: [['Commons', 'https://commons.wikimedia.org']],
  },
  {
    name: 'Photo scoring',
    text: "Cover photos are chosen on Ometto's own server by Places365 (MIT, © Bolei Zhou and MIT CSAIL), idealo's image quality model (Apache 2.0) and OpenCV's YuNet (MIT, © Shiqi Yu).",
    links: [
      ['Places365', 'https://github.com/CSAILVision/places365'],
      ['idealo', 'https://github.com/idealo/image-quality-assessment'],
      ['YuNet', 'https://github.com/opencv/opencv_zoo'],
    ],
  },
];

/** The article's title, from the end of its address. */
function titleOf(url: string): string {
  return decodeURIComponent(url.slice(url.lastIndexOf('/') + 1)).replace(/_/g, ' ');
}

function Link({ label, url }: { label: string; url: string }) {
  return (
    <TouchableOpacity style={styles.linkTouch} onPress={() => Linking.openURL(url)} accessibilityRole="link">
      <Text style={styles.link}>{label}</Text>
    </TouchableOpacity>
  );
}

/** The one place that credits where Ometto's maps, trails, photos and words come from. */
export default function CreditsScreen() {
  const { api } = useAuth();
  const insets = useSafeAreaInsets();
  usePageTitle('Credits');
  const [articles, setArticles] = useState<Article[] | null>(null);
  const [hasError, setHasError] = useState(false);
  const [isListOpen, setIsListOpen] = useState(false);

  const load = useCallback(
    () =>
      api<Article[]>('/routes/credits')
        .then((found) => {
          setArticles(found);
          setHasError(false);
        })
        .catch(() => setHasError(true)),
    [api]
  );
  useEffect(() => {
    load();
  }, [load]);
  useReloadWhenBack(hasError, load);

  return (
    <Screen edges={SCROLL_EDGES}>
      <PageScroll contentContainerStyle={{ paddingBottom: insets.bottom + 24 }}>
        <PeopleHeader word="credits" definition="Where it all comes from." />
        <View style={styles.body}>
          {SOURCES.map((source) => (
            <View key={source.name} style={styles.source}>
              <Text style={styles.name} accessibilityRole="header">{source.name}</Text>
              <Text style={styles.text}>{source.text}</Text>
              <View style={styles.links}>
                {source.links.map(([label, url]) => (
                  <Link key={url} label={label} url={url} />
                ))}
              </View>
            </View>
          ))}
          <View style={styles.source}>
            <Text style={styles.name} accessibilityRole="header">Wikipedia</Text>
            <Text style={styles.text}>
              Trail descriptions are the opening of the articles below, by Wikipedia's contributors, under CC BY-SA 4.0. Each article lists its authors in its history.
            </Text>
            <View style={styles.links}>
              <Link label="Licence" url="https://creativecommons.org/licenses/by-sa/4.0/" />
            </View>
            <TouchableOpacity
              style={styles.linkTouch}
              onPress={() => setIsListOpen(!isListOpen)}
              accessibilityRole="button"
              accessibilityState={{ expanded: isListOpen }}
            >
              <Text style={styles.toggle}>{isListOpen ? 'Hide articles' : 'Show articles'}</Text>
            </TouchableOpacity>
            {isListOpen && hasError && !articles && <LoadError message="Couldn't load the article list." onRetry={load} />}
            {isListOpen && articles?.map((article) => <Link key={article.url} label={titleOf(article.url)} url={article.url} />)}
          </View>
        </View>
      </PageScroll>
    </Screen>
  );
}

const styles = StyleSheet.create({
  body: { paddingHorizontal: Spacing.screen, gap: 24 },
  source: { gap: 4 },
  name: { fontSize: 17, fontWeight: '600', color: Colors.text },
  text: { fontSize: 14, lineHeight: 20, color: Colors.textSecondary },
  links: { flexDirection: 'row', flexWrap: 'wrap', columnGap: 16 },
  linkTouch: { minHeight: 44, justifyContent: 'center' },
  toggle: { fontSize: 14, fontWeight: '600', color: Colors.primary },
  link: { fontSize: 14, color: Colors.primary, textDecorationLine: 'underline' },
});
