import { Redirect } from 'expo-router';

/** The map of all trails is only on the website so far: see explore.web.tsx. */
export default function Explore() {
  return <Redirect href="/dashboard" />;
}
