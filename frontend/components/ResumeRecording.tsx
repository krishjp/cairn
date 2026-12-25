import { useEffect, useRef } from 'react';
import { AppState } from 'react-native';
import { router, usePathname } from 'expo-router';
import { useAuth } from '../context/AuthContext';
import { notify } from '../lib/dialogs';
import { resumeOnOpen, tidyUp } from '../lib/recorder/recorder';
import { gapText } from '../lib/recorder/summary';

const LAUNCHED_AT = Date.now();
let hasRun = false;

/** Once per launch, whichever screen opens first: carry on with a hike that was never finished. */
export function ResumeRecording() {
  const { isLoading } = useAuth();
  const path = useRef('');
  path.current = usePathname();

  useEffect(() => {
    // Wait for the saved session, so a redirect from the first screen can't undo the move below
    if (isLoading || hasRun) return;
    const run = async () => {
      if (hasRun) return;
      hasRun = true;
      try {
        tidyUp();
      } catch (e) {
        console.error('Could not tidy up recordings:', e);
      }
      try {
        const result = await resumeOnOpen(LAUNCHED_AT);
        if (result?.kind === 'resumed') {
          notify('Recording again', gapText(result) ?? undefined);
        } else if (result) {
          if (path.current !== '/record') router.push('/record');
          notify('Your hike is not being recorded', result.message);
        }
      } catch (e) {
        console.error('Could not resume the recording:', e);
      }
    };
    // The system can start the app in the background, where location updates can't be started
    if (AppState.currentState === 'active') {
      run();
      return;
    }
    const subscription = AppState.addEventListener('change', (state) => state === 'active' && run());
    return () => subscription.remove();
  }, [isLoading]);

  return null;
}
