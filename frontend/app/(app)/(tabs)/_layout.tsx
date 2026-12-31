import { Tabs } from 'expo-router';
import { TabBar } from '../../../components/TabBar';
import { Colors } from '../../../constants/Colors';

/** The pages people switch between. Each stays as it was left; anything opened from them covers the bar. */
export default function TabsLayout() {
  return (
    <Tabs tabBar={(props) => <TabBar {...props} />} screenOptions={{ headerShown: false, sceneStyle: { backgroundColor: Colors.background } }}>
      <Tabs.Screen name="dashboard" />
      <Tabs.Screen name="explore" />
    </Tabs>
  );
}
