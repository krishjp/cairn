import { useRef, useState } from 'react';
import { useAuth } from '../context/AuthContext';
import type { TrailSummary } from '../lib/sections';
import { useReloadWhenBack } from './useReloadWhenBack';

export type TrailResult = TrailSummary & { rating?: number | null };

const MIN_QUERY_LENGTH = 3;

/** Search-as-you-type over the trail database. */
export function useTrailSearch() {
  const { api } = useAuth();
  const [query, setQuery] = useState('');
  const [results, setResults] = useState<TrailResult[]>([]);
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
      setIsSearching(false);
      return;
    }

    setIsSearching(true);
    try {
      const data = await api<TrailResult[]>('/routes/search', { query: { q } });
      if (latestQuery.current !== q) return; // A newer search has replaced this one
      setResults(data);
      setHasNoResults(data.length === 0);
    } catch (err) {
      console.error('Trail search failed:', err);
      if (latestQuery.current === q) {
        setResults([]);
        setHasError(true);
      }
    } finally {
      if (latestQuery.current === q) setIsSearching(false);
    }
  };

  useReloadWhenBack(hasError, () => search(query));

  return { query, results, isSearching, hasNoResults, hasError, search, clear: () => search('') };
}
