import { StyleSheet, Text } from 'react-native';
import { Screen } from '../components/Screen';
import { Colors } from '../constants/Colors';

export default function Record() {
  return (
    <Screen>
      <Text style={styles.text}>Recording a hike needs the Cairn app on a phone.</Text>
    </Screen>
  );
}

const styles = StyleSheet.create({
  text: { color: Colors.textSecondary, fontSize: 16, padding: 24 },
});
