import React, { useCallback, useState } from 'react';
import { View, Text, StyleSheet, ScrollView, TouchableOpacity, Image, ActivityIndicator } from 'react-native';
import { router, useFocusEffect, useLocalSearchParams } from 'expo-router';
import { Ionicons } from '@expo/vector-icons';
import { Colors } from '../../../constants/Colors';
import { useAuth } from '../../../context/AuthContext';
import { LogHikeSheet } from '../../../components/LogHikeSheet';
import { MapCredit } from '../../../components/MapCredit';
import { Screen } from '../../../components/Screen';
import { ApiError } from '../../../lib/api';
import { formatMile, formatMiles } from '../../../lib/format';
import { goBack } from '../../../lib/navigation';
import { byRating, Section, toMileText, TrailSections, TrailSummary } from '../../../lib/sections';

const formatRating = (rating?: number | null) => (typeof rating === 'number' ? rating.toFixed(2) : '--');

export default function RouteDetailScreen() {
  const { id } = useLocalSearchParams<{ id: string }>();
  const { api } = useAuth();
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [route, setRoute] = useState<any>(null);
  const [viewMode, setViewMode] = useState<'friends' | 'global'>('friends');
  const [currentImageIndex, setCurrentImageIndex] = useState(0);
  // Null when the trail has none; 'error' when they couldn't be loaded
  const [sections, setSections] = useState<Section[] | 'error' | null>(null);
  const [logging, setLogging] = useState<TrailSummary | null>(null);

  // Also runs on return from ranking, to show the new score; the page stays up meanwhile
  useFocusEffect(useCallback(() => {
    let isCurrent = true;
    api(`/ranking/route/${id}`)
      .then((data) => {
        if (!isCurrent) return;
        setRoute(data);
        setError(null);
        if (!data.section_count) return setSections(null);
        return api<TrailSections>(`/routes/${id}/sections`)
          .then((result) => isCurrent && setSections([...result.sections].sort(byRating)))
          .catch(() => isCurrent && setSections('error'));
      })
      .catch((e) => {
        if (!isCurrent) return;
        const isMissing = e instanceof ApiError && [404, 422].includes(e.status);
        setError(isMissing ? 'Hike not found.' : "Couldn't load this hike. Please try again.");
      })
      .finally(() => isCurrent && setLoading(false));
    return () => {
      isCurrent = false;
    };
  }, [id, api]));

  if (loading) {
    return (
      <Screen>
        <View style={styles.centered}>
          <ActivityIndicator size="large" color={Colors.primary} />
        </View>
      </Screen>
    );
  }

  if (error || !route) {
    return (
      <Screen>
        <View style={styles.centered}>
          <Text style={styles.errorText}>{error}</Text>
          <TouchableOpacity onPress={goBack} style={styles.backButton} accessibilityRole="button">
            <Text style={styles.backButtonText}>Go Back</Text>
          </TouchableOpacity>
        </View>
      </Screen>
    );
  }

  const images: string[] = route.images ?? [];
  const showImage = (offset: number) =>
    setCurrentImageIndex((prev) => (prev + offset + images.length) % images.length);
  // Older ratings may have been saved with an empty comment
  const reviews = route.reviews[viewMode].filter((review: any) => review.text?.trim());

  return (
    <Screen>
      <ScrollView showsVerticalScrollIndicator={false}>
        <View style={styles.imageHeader}>
          {images.length > 0 ? (
            <Image
              source={{ uri: images[currentImageIndex] }}
              style={styles.headerImage}
              resizeMode="cover"
              accessibilityLabel={`Photo of ${route.name}`}
            />
          ) : (
            <View style={[styles.headerImage, styles.placeholderImage]}>
              <Ionicons name="image-outline" size={48} color={Colors.border} />
            </View>
          )}

          <TouchableOpacity style={styles.backCircle} onPress={goBack} accessibilityRole="button" accessibilityLabel="Go back">
            <Ionicons name="chevron-back" size={24} color="#FFF" />
          </TouchableOpacity>

          {images.length > 1 && (
            <View style={styles.sliderControls}>
              <TouchableOpacity onPress={() => showImage(-1)} style={styles.sliderBtn} accessibilityRole="button" accessibilityLabel="Previous photo">
                <Ionicons name="chevron-back" size={18} color="#FFF" />
              </TouchableOpacity>
              <Text style={styles.sliderText}>{currentImageIndex + 1} / {images.length}</Text>
              <TouchableOpacity onPress={() => showImage(1)} style={styles.sliderBtn} accessibilityRole="button" accessibilityLabel="Next photo">
                <Ionicons name="chevron-forward" size={18} color="#FFF" />
              </TouchableOpacity>
            </View>
          )}
        </View>

        {/* Overlaps the photo by a fixed amount and grows downward for long names */}
        <View style={styles.titleBox}>
          <Text style={[styles.routeName, route.name.length > 24 && styles.routeNameLong]} accessibilityRole="header">
            {route.name}
          </Text>
          <Text style={styles.titleSub}>
            noun • {route.parent ? 'section' : 'trail'}
            {route.length_m ? ` • ${formatMiles(route.length_m)}` : ''}
          </Text>
          {route.parent && (
            <TouchableOpacity
              style={styles.parentLink}
              onPress={() => router.push(`/route/${route.parent.id}`)}
              accessibilityRole="link"
            >
              <Text style={styles.parentText}>
                part of <Text style={styles.parentName}>{route.parent.name}</Text>
                {typeof route.start_m === 'number' && typeof route.end_m === 'number'
                  ? `, ${formatMile(route.start_m)} to ${toMileText(route.end_m)}`
                  : ''}
              </Text>
              <Ionicons name="chevron-forward" size={16} color={Colors.primary} />
            </TouchableOpacity>
          )}
        </View>

        <View style={styles.content}>
          <TouchableOpacity style={styles.logButton} onPress={() => setLogging(route)} accessibilityRole="button">
            <Ionicons name="checkmark" size={20} color="white" />
            <Text style={styles.logButtonText}>I hiked this</Text>
          </TouchableOpacity>

          <View style={styles.ratingGrid}>
            {[
              ['Personal', route.personal_rating],
              ['Circle', route.circle_avg],
              ['Global', route.global_rating],
            ].map(([label, rating]) => (
              <View key={label} style={styles.ratingBox}>
                <Text style={styles.ratingValue}>{formatRating(rating)}</Text>
                <Text style={styles.ratingLabel}>{label}</Text>
              </View>
            ))}
          </View>

          {!route.show_scores && (
            <Text style={styles.hiddenScores}>Scores stay hidden until you rank at least 5 hikes.</Text>
          )}

          <View style={styles.section}>
            <Text style={styles.sectionTitle}>About this hike</Text>
            <Text style={styles.descriptionText}>
              {route.description || 'No description available yet for this trail.'}
            </Text>
          </View>

          {sections && (
            <View style={styles.section}>
              <Text style={styles.sectionTitle}>Sections</Text>
              {sections === 'error' ? (
                <Text style={styles.descriptionText}>Couldn't load the sections of this trail.</Text>
              ) : (
                sections.map((section) => (
                  <View key={section.id} style={styles.sectionRow}>
                    <TouchableOpacity
                      style={styles.sectionLink}
                      onPress={() => router.push(`/route/${section.id}`)}
                      accessibilityRole="link"
                    >
                      <Text style={styles.sectionName}>{section.name}</Text>
                      <Text style={styles.sectionFacts}>
                        {formatMiles(section.length_m)} • {section.rating === null || !route.show_scores ? '' : `${formatRating(section.rating)} • `}
                        {section.rating_count === 0 ? 'not ranked yet' : `ranked by ${section.rating_count}`}
                      </Text>
                    </TouchableOpacity>
                    <TouchableOpacity
                      style={styles.sectionLog}
                      onPress={() => setLogging({ ...section, parent: { id: route.id, name: route.name } })}
                      accessibilityRole="button"
                      accessibilityLabel={`I hiked ${section.name}`}
                    >
                      <Text style={styles.sectionLogText}>I hiked this</Text>
                    </TouchableOpacity>
                  </View>
                ))
              )}
            </View>
          )}

          <View style={styles.section}>
            <View style={styles.reviewHeader}>
              <Text style={[styles.sectionTitle, { marginBottom: 0 }]}>Reviews</Text>
              <View style={styles.toggleContainer}>
                {(['friends', 'global'] as const).map((mode) => (
                  <TouchableOpacity
                    key={mode}
                    onPress={() => setViewMode(mode)}
                    style={[styles.toggleBtn, viewMode === mode && styles.toggleBtnActive]}
                    accessibilityRole="tab"
                    aria-selected={viewMode === mode}
                  >
                    <Text style={[styles.toggleText, viewMode === mode && styles.toggleTextActive]}>
                      {mode === 'friends' ? 'Circle' : 'Global'}
                    </Text>
                  </TouchableOpacity>
                ))}
              </View>
            </View>

            {reviews.length > 0 ? (
              reviews.map((review: any, index: number) => (
                <View key={index} style={styles.reviewCard}>
                  <View style={styles.reviewUserRow}>
                    <View style={{ flex: 1 }}>
                      <Text style={styles.reviewUser}>{review.user}</Text>
                      <Text style={styles.reviewDate}>{new Date(review.date).toLocaleDateString()}</Text>
                    </View>
                    {typeof review.rating === 'number' && (
                      <View style={styles.reviewRatingBadge}>
                        <Text style={styles.reviewRatingText}>{formatRating(review.rating)}</Text>
                      </View>
                    )}
                  </View>
                  <Text style={styles.reviewText}>"{review.text}"</Text>
                </View>
              ))
            ) : (
              <Text style={styles.emptyText}>
                {viewMode === 'friends' ? 'No reviews from your circle yet.' : 'No reviews yet.'}
              </Text>
            )}
          </View>
          <MapCredit />
        </View>
      </ScrollView>
      <LogHikeSheet trail={logging} onClose={() => setLogging(null)} />
    </Screen>
  );
}

const styles = StyleSheet.create({
  centered: {
    flex: 1,
    justifyContent: 'center',
    alignItems: 'center',
    padding: 24,
  },
  backButton: {
    paddingHorizontal: 24,
    paddingVertical: 12,
    backgroundColor: Colors.primary,
  },
  backCircle: {
    position: 'absolute',
    top: 16,
    left: 16,
    width: 44,
    height: 44,
    borderRadius: 22,
    backgroundColor: 'rgba(0,0,0,0.5)',
    justifyContent: 'center',
    alignItems: 'center',
  },
  sliderControls: {
    position: 'absolute',
    top: 16,
    right: 16,
    flexDirection: 'row',
    alignItems: 'center',
    backgroundColor: 'rgba(0,0,0,0.5)',
    borderRadius: 4,
  },
  sliderBtn: {
    width: 44,
    height: 44,
    justifyContent: 'center',
    alignItems: 'center',
  },
  sliderText: {
    color: '#FFF',
    fontSize: 12,
    fontWeight: '700',
  },
  titleBox: {
    marginTop: -64,
    marginHorizontal: 24,
    backgroundColor: Colors.cardBackground,
    padding: 20,
    borderRadius: 2, // Minimalist dictionary feel
    borderWidth: 1,
    borderColor: Colors.border,
  },
  routeName: {
    color: Colors.text,
    fontSize: 40, // Large dictionary word
    fontWeight: '300',
    letterSpacing: -1,
  },
  routeNameLong: {
    fontSize: 28,
    letterSpacing: -0.5,
  },
  titleSub: {
    color: Colors.primary,
    fontSize: 14,
    marginTop: 4,
    fontStyle: 'italic', // Part of speech style
  },
  parentLink: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 4,
    minHeight: 44,
    marginBottom: -12,
  },
  parentText: {
    flexShrink: 1,
    color: Colors.textSecondary,
    fontSize: 14,
  },
  parentName: {
    color: Colors.primary,
    fontWeight: '600',
  },
  sectionRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 12,
    paddingVertical: 12,
    borderBottomWidth: 1,
    borderBottomColor: Colors.border,
  },
  sectionLink: {
    flex: 1,
    minWidth: 0,
    minHeight: 40,
    justifyContent: 'center',
  },
  sectionName: {
    color: Colors.text,
    fontSize: 16,
  },
  sectionFacts: {
    color: Colors.textSecondary,
    fontSize: 13,
    marginTop: 2,
  },
  sectionLog: {
    minHeight: 40,
    justifyContent: 'center',
    paddingHorizontal: 12,
    borderWidth: 1,
    borderColor: Colors.primary,
  },
  sectionLogText: {
    color: Colors.primary,
    fontSize: 11,
    fontWeight: '800',
    textTransform: 'uppercase',
  },
  content: {
    padding: 24,
    paddingTop: 32,
  },
  logButton: {
    flexDirection: 'row',
    minHeight: 48,
    gap: 8,
    alignItems: 'center',
    justifyContent: 'center',
    backgroundColor: Colors.primary,
    marginBottom: 32,
  },
  logButtonText: {
    color: 'white',
    fontSize: 16,
    fontWeight: '600',
  },
  hiddenScores: {
    color: Colors.textSecondary,
    fontSize: 13,
    textAlign: 'center',
    marginTop: -16,
    marginBottom: 32,
  },
  toggleBtn: {
    minHeight: 40,
    justifyContent: 'center',
    paddingHorizontal: 14,
  },
  errorText: {
    color: Colors.text,
    fontSize: 16,
    marginBottom: 20,
  },
  backButtonText: {
    color: '#FFF',
    fontWeight: 'bold',
  },
  imageHeader: {
    height: 300,
    width: '100%',
  },
  headerImage: {
    width: '100%',
    height: '100%',
  },
  placeholderImage: {
    backgroundColor: Colors.cardBackground,
    justifyContent: 'center',
    alignItems: 'center',
  },
  ratingGrid: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    marginBottom: 32,
    borderBottomWidth: 1,
    borderBottomColor: Colors.border,
    paddingBottom: 24,
  },
  ratingBox: {
    alignItems: 'center',
    flex: 1,
  },
  ratingValue: {
    fontSize: 28,
    color: Colors.text,
    fontWeight: '300',
  },
  ratingLabel: {
    fontSize: 10,
    color: Colors.textSecondary,
    marginTop: 4,
    textTransform: 'uppercase',
    letterSpacing: 1,
    fontWeight: '600',
  },
  section: {
    marginBottom: 32,
  },
  sectionTitle: {
    fontSize: 16,
    color: Colors.text,
    fontWeight: '700',
    marginBottom: 12,
    textTransform: 'lowercase',
    letterSpacing: 0.5,
  },
  descriptionText: {
    fontSize: 15,
    color: Colors.textSecondary,
    lineHeight: 24,
    fontWeight: '300',
  },
  reviewHeader: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    alignItems: 'center',
    marginBottom: 20,
  },
  toggleContainer: {
    flexDirection: 'row',
    backgroundColor: Colors.surface,
    borderRadius: 2, // Sharp
    padding: 2,
    borderWidth: 1,
    borderColor: Colors.border,
  },
  toggleBtnActive: {
    backgroundColor: Colors.border,
  },
  toggleText: {
    fontSize: 10,
    color: Colors.textSecondary,
    fontWeight: '600',
    textTransform: 'uppercase',
  },
  toggleTextActive: {
    color: Colors.text,
  },
  reviewCard: {
    padding: 16,
    backgroundColor: Colors.cardBackground,
    borderRadius: 2, // Sharp
    marginBottom: 16,
    borderWidth: 1,
    borderColor: Colors.border,
  },
  reviewUserRow: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    gap: 12,
    marginBottom: 8,
  },
  reviewUser: {
    color: Colors.primary,
    fontWeight: '700',
    fontSize: 13,
  },
  reviewDate: {
    color: Colors.textSecondary,
    fontSize: 11,
    fontWeight: '300',
  },
  reviewRatingBadge: {
    paddingHorizontal: 8,
    paddingVertical: 4,
    backgroundColor: Colors.surface,
    borderWidth: 1,
    borderColor: Colors.primary,
    borderRadius: 2,
    alignSelf: 'flex-start',
  },
  reviewRatingText: {
    color: Colors.primary,
    fontSize: 12,
    fontWeight: '700',
  },
  reviewText: {
    color: Colors.text,
    fontSize: 14,
    fontStyle: 'italic',
    lineHeight: 22,
    fontWeight: '300',
  },
  emptyText: {
    color: Colors.textSecondary,
    fontStyle: 'italic',
    textAlign: 'center',
    marginTop: 20,
  },
});
