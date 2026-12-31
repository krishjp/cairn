import { useRef, useState } from 'react';
import { useAuth } from '../context/AuthContext';
import type { TrailSummary } from '../lib/sections';
import { useReloadWhenBack } from './useReloadWhenBack';

export type TrailResult = TrailSummary & { rating?: number | null };

/** A park, state or town to look around. */
export interface Place {
  kind: 'park' | 'state' | 'town';
  name: string;
  /** The state a town is in. */
  detail: string | null;
  trail_count: number;
  /** West, south, east, north. */
  bounds: [number, number, number, number];
}

const MIN_QUERY_LENGTH = 3;

/** Search-as-you-type over the trail database, and with `withPlaces` over places too. */
export function useTrailSearch({ withPlaces = false } = {}) {
  const { api } = useAuth();
  const [query, setQuery] = useState('');
  const [results, setResults] = useState<TrailResult[]>([]);
  const [places, setPlaces] = useState<Place[]>([]);
  const [isSearching, setIsSearching] = useState(false);
  const [hasNoResults, setHasNoResults] = useState(false);
  const [hasError, setHasError] = useState(false);
  const latestQuery = useRef('');

  const search = async (text: string) => {
    setQuery(text);
    setHasNoResults(false);
    setHasError(false);
    const q = text.trim();
    latestQuery.current = q;
    if (q.length < MIN_QUERY_LENGTH) {
      setResults([]);
      setPlaces([]);
      setIsSearching(false);
      return;
    }

    setIsSearching(true);
    try {
      const [data, found] = await Promise.all([
        api<TrailResult[]>('/routes/search', { query: { q } }),
        // Trails are still worth showing without them
        withPlaces ? api<Place[]>('/routes/places', { query: { q } }).catch(() => []) : [],
      ]);
      if (latestQuery.current !== q) return; // A newer search has replaced this one
      setResults(data);
      setPlaces(found);
      setHasNoResults(data.length + found.length === 0);
    } catch (err) {
      console.error('Trail search failed:', err);
      if (latestQuery.current === q) {
        setResults([]);
        setPlaces([]);
        setHasError(true);
      }
    } finally {
      if (latestQuery.current === q) setIsSearching(false);
    }
  };

  useReloadWhenBack(hasError, () => search(query));

  return { query, results, places, isSearching, hasNoResults, hasError, search, clear: () => search('') };
}
