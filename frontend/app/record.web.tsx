import { StyleSheet, Text } from 'react-native';
import { PeopleHeader } from '../components/People';
import { Screen } from '../components/Screen';
import { Colors } from '../constants/Colors';
import { Spacing } from '../constants/Layout';
import { usePageTitle } from '../hooks/usePageTitle';

export default function Record() {
  usePageTitle('Record a hike');
  return (
    <Screen>
      <PeopleHeader word="record" definition="a hike" />
      <Text style={styles.text}>
        Recording a hike needs the Ometto app on a phone or iPad. A GPX file from any other recorder can be added under My Rankings.
      </Text>
    </Screen>
  );
}

const styles = StyleSheet.create({
  text: { color: Colors.textSecondary, fontSize: 16, lineHeight: 24, paddingHorizontal: Spacing.screen },
});
