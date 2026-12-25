// The location task must be defined before any screen mounts: the OS can start the app in the
// background, with no UI, just to deliver location updates.
import './lib/recorder/task';
import 'expo-router/entry';
