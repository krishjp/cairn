import { useEffect, useRef } from 'react';
import { ScrollView } from 'react-native';

/**
 * For pages that ask one thing after another. Goes back to the top for each, so that a button of the next
 * isn't under the finger that answered the last.
 */
export function useTopOnChange(key: string) {
  const scroller = useRef<ScrollView>(null);
  useEffect(() => {
    scroller.current?.scrollTo({ y: 0, animated: false });
  }, [key]);
  return scroller;
}
