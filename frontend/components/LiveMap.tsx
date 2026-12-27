import React, { useEffect, useMemo, useRef, useState } from 'react';
import { StyleSheet, TouchableOpacity, View } from 'react-native';
import { Camera, CameraRef, GeoJSONSource, Layer, Map, MapRef } from '@maplibre/maplibre-react-native';
import { Ionicons } from '@expo/vector-icons';
import { Colors } from '../constants/Colors';
import { Radius } from '../constants/Layout';
import { mapStyle, offlineStyle } from '../lib/mapStyle';
import { boundsOf, type LinePoint, type LngLat, MAP_PADDING } from '../lib/trailMap';
import { TileCredit } from './MapCredit';
import { ZoomButtons } from './ZoomButtons';

/** Close enough to see the next few turns. */
const WALKING_ZOOM = 16;

interface Props {
  /** The trail being followed, if any. */
  line?: LinePoint[];
  /** What has been walked, one list for each unbroken stretch. */
  track: LngLat[][];
  here: LngLat | null;
  /** For a saved trail: the address its map was saved from. */
  tiles?: string;
}

const lineOf = (coordinates: LngLat[][]): GeoJSON.Feature => ({ type: 'Feature', properties: {}, geometry: { type: 'MultiLineString', coordinates } });
const pointsOf = (points: LngLat[]): GeoJSON.Feature => ({ type: 'Feature', properties: {}, geometry: { type: 'MultiPoint', coordinates: points } });
const round = { 'line-cap': 'round', 'line-join': 'round' } as const;

/** The map of a hike under way: the trail, what has been walked and where the hiker is. It follows them until moved. */
export function LiveMap({ line, track, here, tiles }: Props) {
  const map = useRef<MapRef>(null);
  const camera = useRef<CameraRef>(null);
  const [isFollowing, setIsFollowing] = useState(true);
  const [initialViewState] = useState(() =>
    here ? { center: here, zoom: WALKING_ZOOM } : line ? { bounds: boundsOf(line, null, null), padding: MAP_PADDING } : { zoom: 1 }
  );
  const style = useMemo(() => (tiles ? offlineStyle(tiles) : mapStyle), [tiles]);
  const trail = useMemo(() => (line ? lineOf([line.map(([lon, lat]) => [lon, lat])]) : null), [line]);
  const ends = useMemo(() => (line ? pointsOf([line[0], line[line.length - 1]].map(([lon, lat]) => [lon, lat])) : null), [line]);

  // The first position brings the map in close
  const isPlaced = useRef(here !== null);
  useEffect(() => {
    if (!here || !isFollowing) return;
    camera.current?.easeTo({ center: here, duration: 500, ...(!isPlaced.current && { zoom: WALKING_ZOOM }) });
    isPlaced.current = true;
  }, [here?.[0], here?.[1], isFollowing]);

  const showAll = () => {
    const shown = line ?? track.flat().map(([lon, lat]): LinePoint => [lon, lat, 0]);
    if (shown.length < 2) return;
    setIsFollowing(false);
    camera.current?.fitBounds(boundsOf(shown, null, null), { padding: MAP_PADDING, duration: 500 });
  };

  return (
    <View style={styles.fill}>
      <Map
        ref={map}
        style={styles.fill}
        mapStyle={style}
        touchRotate={false}
        touchPitch={false}
        attribution={false}
        logo={false}
        compass={false}
        // A finger on the map takes it from following
        onRegionWillChange={(event) => event.nativeEvent.userInteraction && setIsFollowing(false)}
      >
        <Camera ref={camera} initialViewState={initialViewState} />
        {trail && (
          <GeoJSONSource id="live-trail" data={trail}>
            <Layer id="live-trail-line" type="line" layout={round} paint={{ 'line-color': '#4AA8E0', 'line-width': 7, 'line-opacity': 0.9 }} />
          </GeoJSONSource>
        )}
        {ends && (
          <GeoJSONSource id="live-ends" data={ends}>
            <Layer id="live-ends-dot" type="circle" paint={{ 'circle-color': Colors.background, 'circle-radius': 6, 'circle-stroke-color': '#4AA8E0', 'circle-stroke-width': 3 }} />
          </GeoJSONSource>
        )}
        <GeoJSONSource id="live-track" data={lineOf(track.filter((stretch) => stretch.length > 1))}>
          <Layer id="live-track-line" type="line" layout={round} paint={{ 'line-color': Colors.primary, 'line-width': 4 }} />
        </GeoJSONSource>
        <GeoJSONSource id="live-here" data={pointsOf(here ? [here] : [])}>
          <Layer id="live-here-halo" type="circle" paint={{ 'circle-color': '#FFB300', 'circle-radius': 18, 'circle-opacity': 0.25 }} />
          <Layer id="live-here-dot" type="circle" paint={{ 'circle-color': '#FFB300', 'circle-radius': 8, 'circle-stroke-color': Colors.text, 'circle-stroke-width': 3 }} />
        </GeoJSONSource>
      </Map>
      <ZoomButtons
        onZoom={async (levels) => {
          const zoom = await map.current?.getZoom();
          if (zoom !== undefined) camera.current?.zoomTo(zoom + levels, { duration: 200 });
        }}
      />
      <View style={styles.buttons}>
        <TouchableOpacity style={styles.button} onPress={showAll} accessibilityRole="button" accessibilityLabel={line ? 'Show the whole trail' : 'Show the whole hike'}>
          <Ionicons name="scan-outline" size={22} color={Colors.text} />
        </TouchableOpacity>
        <TouchableOpacity
          style={styles.button}
          onPress={() => {
            setIsFollowing(true);
            if (here) camera.current?.easeTo({ center: here, zoom: WALKING_ZOOM, duration: 400 });
          }}
          accessibilityRole="button"
          accessibilityState={{ selected: isFollowing }}
          accessibilityLabel="Follow my location"
        >
          <Ionicons name={isFollowing ? 'navigate' : 'navigate-outline'} size={22} color={isFollowing ? Colors.primary : Colors.text} />
        </TouchableOpacity>
      </View>
      <TileCredit />
    </View>
  );
}

const styles = StyleSheet.create({
  fill: { flex: 1 },
  buttons: { position: 'absolute', right: 8, bottom: 40, gap: 8 },
  button: { width: 44, height: 44, borderRadius: Radius.control, alignItems: 'center', justifyContent: 'center', backgroundColor: Colors.background, borderWidth: 1, borderColor: Colors.border },
});
