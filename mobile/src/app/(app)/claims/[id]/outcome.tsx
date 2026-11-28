import React from 'react';
import { View, Text, ScrollView, StyleSheet } from 'react-native';
import { useLocalSearchParams } from 'expo-router';
import { useQuery } from '@tanstack/react-query';
import { apiClient } from '../../../../api/client';
import { CitedClause } from '../../../../api/generated/client';

export default function OutcomeScreen() {
  const { id: claimId } = useLocalSearchParams<{ id: string }>();

  const { data: outcome, isLoading, error } = useQuery({
    queryKey: ['outcome', claimId],
    queryFn: () => apiClient.getOutcome(claimId!),
    enabled: !!claimId,
  });

  if (isLoading) {
    return (
      <View style={styles.center}>
        <Text style={styles.infoText}>Loading human-approved outcome...</Text>
      </View>
    );
  }

  if (error || !outcome) {
    return (
      <View style={styles.center}>
        <Text style={styles.errorText}>Claim is still undergoing human review.</Text>
      </View>
    );
  }

  return (
    <ScrollView style={styles.container} contentContainerStyle={styles.content}>
      <Text style={styles.title}>Claim Resolution</Text>
      <View style={styles.badgeRow}>
        <View style={styles.outcomeBadge}>
          <Text style={styles.outcomeText}>Decision: {outcome.outcome.toUpperCase()}</Text>
        </View>
        <View style={styles.approvedBadge}>
          <Text style={styles.approvedText}>✓ Human Adjuster Approved</Text>
        </View>
      </View>

      <Text testID="outcome.summary" style={styles.summaryText}>
        {outcome.summary}
      </Text>

      {/* Cited clauses - up to 2 key clauses */}
      <Text style={styles.sectionHeader}>Governing Policy Clauses</Text>
      {outcome.citedClauses?.map((c: CitedClause, idx: number) => {
        const parts = c.clauseId.split(':');
        const sectionBadge = parts.length >= 4 ? `Section: ${parts[2]} • Page ${parts[3]}` : null;
        return (
          <View key={idx} style={styles.clauseCard}>
            <View style={styles.clauseHeaderRow}>
              <Text style={styles.clauseId}>{c.clauseId}</Text>
              {sectionBadge && <Text style={styles.sectionBadgeText}>{sectionBadge}</Text>}
            </View>
            <Text style={styles.clauseExcerpt}>"{c.excerpt}"</Text>
            <Text style={styles.clauseExplanation}>{c.explanation}</Text>
          </View>
        );
      })}

      {/* Next steps */}
      <Text style={styles.sectionHeader}>Next Steps</Text>
      {outcome.nextSteps?.map((step: string, idx: number) => (
        <View key={idx} style={styles.stepRow}>
          <Text style={styles.stepNum}>{idx + 1}.</Text>
          <Text style={styles.stepText}>{step}</Text>
        </View>
      ))}
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  container: { flex: 1, backgroundColor: '#F8FAFC' },
  content: { padding: 20 },
  center: { flex: 1, justifyContent: 'center', alignItems: 'center', padding: 20 },
  infoText: { fontSize: 16, color: '#64748B' },
  errorText: { fontSize: 16, color: '#DC2626', textAlign: 'center' },
  title: { fontSize: 24, fontWeight: 'bold', color: '#0F172A', marginBottom: 12 },
  badgeRow: { flexDirection: 'row', alignItems: 'center', gap: 8, marginBottom: 16 },
  outcomeBadge: { backgroundColor: '#DCFCE7', paddingVertical: 6, paddingHorizontal: 12, borderRadius: 6 },
  outcomeText: { color: '#166534', fontWeight: 'bold', fontSize: 14 },
  approvedBadge: { backgroundColor: '#EFF6FF', paddingVertical: 6, paddingHorizontal: 10, borderRadius: 6, borderWidth: 1, borderColor: '#BFDBFE' },
  approvedText: { color: '#1E40AF', fontWeight: '600', fontSize: 12 },
  summaryText: { fontSize: 16, color: '#334155', lineHeight: 24, marginBottom: 24 },
  sectionHeader: { fontSize: 18, fontWeight: 'bold', color: '#1E293B', marginBottom: 12, marginTop: 8 },
  clauseCard: { backgroundColor: '#FFF', padding: 14, borderRadius: 8, borderWidth: 1, borderColor: '#CBD5E1', marginBottom: 12 },
  clauseHeaderRow: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', marginBottom: 4 },
  clauseId: { fontSize: 13, fontWeight: 'bold', color: '#1A56DB' },
  sectionBadgeText: { fontSize: 11, color: '#64748B', fontWeight: '500' },
  clauseExcerpt: { fontSize: 13, fontStyle: 'italic', color: '#475569', marginBottom: 6, marginTop: 4 },
  clauseExplanation: { fontSize: 13, color: '#1E293B' },
  stepRow: { flexDirection: 'row', marginBottom: 8 },
  stepNum: { fontSize: 14, fontWeight: 'bold', color: '#1A56DB', marginRight: 6 },
  stepText: { fontSize: 14, color: '#334155', flex: 1 },
});
