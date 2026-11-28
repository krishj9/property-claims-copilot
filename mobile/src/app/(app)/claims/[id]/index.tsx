import React from 'react';
import { View, Text, TouchableOpacity, FlatList, StyleSheet } from 'react-native';
import { useLocalSearchParams, useRouter } from 'expo-router';
import { useQuery } from '@tanstack/react-query';
import { apiClient } from '../../../../api/client';

export default function ClaimDetailScreen() {
  const { id: claimId } = useLocalSearchParams<{ id: string }>();
  const router = useRouter();

  const { data: claimDetail } = useQuery({
    queryKey: ['claim', claimId],
    queryFn: () => apiClient.getClaim(claimId!),
    enabled: !!claimId,
    refetchInterval: 3000,
  });

  const claim = claimDetail?.claim;

  const formatStatus = (status?: string) => {
    switch (status) {
      case 'processing':
        return 'Processing Analysis';
      case 'adjuster_review':
        return 'Under Adjuster Review';
      case 'needs_info':
        return 'Information Needed';
      case 'resolved':
        return 'Resolved';
      default:
        return status ? status.replace('_', ' ') : 'Processing';
    }
  };

  return (
    <View style={styles.container}>
      <View style={styles.header}>
        <Text style={styles.title}>Claim {claim?.claimReference || claimId}</Text>
        <Text style={styles.statusBadge}>Status: {formatStatus(claim?.status)}</Text>
      </View>

      {/* Outcome link if resolved */}
      {claim?.status === 'resolved' && (
        <TouchableOpacity
          style={styles.outcomeBanner}
          onPress={() => router.push(`/(app)/claims/${claimId}/outcome`)}
        >
          <Text style={styles.outcomeBannerText}>★ Human-Approved Outcome Ready → View Resolution</Text>
        </TouchableOpacity>
      )}

      {/* Timeline */}
      <Text style={styles.sectionTitle}>Claim Timeline</Text>
      <FlatList
        data={claimDetail?.timeline || []}
        keyExtractor={(item) => item.eventId}
        renderItem={({ item }) => (
          <View style={styles.timelineItem}>
            <View style={styles.bullet} />
            <View style={styles.timelineContent}>
              <Text style={styles.timelineTitle}>{item.title}</Text>
              <Text style={styles.timelineDate}>{item.occurredAt}</Text>
            </View>
          </View>
        )}
      />

      {/* Adjuster Requests anchor and fulfillment */}
      <View style={styles.requestsSection}>
        <TouchableOpacity testID="detail.requests" style={styles.requestsBtn}>
          <Text style={styles.requestsText}>Adjuster Requests (0 pending)</Text>
        </TouchableOpacity>
        <TouchableOpacity
          testID="request.fulfill"
          style={styles.fulfillBtn}
          onPress={() => router.push(`/(app)/claims/${claimId}/evidence`)}
        >
          <Text style={styles.fulfillBtnText}>Fulfill Information Request</Text>
        </TouchableOpacity>
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  container: { flex: 1, backgroundColor: '#F8FAFC', padding: 20 },
  header: { marginBottom: 20 },
  title: { fontSize: 24, fontWeight: 'bold', color: '#0F172A' },
  statusBadge: { fontSize: 14, color: '#2563EB', fontWeight: '600', marginTop: 4 },
  outcomeBanner: { backgroundColor: '#DCFCE7', padding: 14, borderRadius: 8, borderWidth: 1, borderColor: '#86EFAC', marginBottom: 20 },
  outcomeBannerText: { color: '#166534', fontWeight: 'bold', fontSize: 14 },
  sectionTitle: { fontSize: 18, fontWeight: 'bold', color: '#1E293B', marginBottom: 12 },
  timelineItem: { flexDirection: 'row', alignItems: 'flex-start', marginBottom: 16 },
  bullet: { width: 10, height: 10, borderRadius: 5, backgroundColor: '#1A56DB', marginTop: 5, marginRight: 12 },
  timelineContent: { flex: 1 },
  timelineTitle: { fontSize: 15, fontWeight: '600', color: '#334155' },
  timelineDate: { fontSize: 12, color: '#94A3B8', marginTop: 2 },
  requestsSection: { marginTop: 20 },
  requestsBtn: { backgroundColor: '#E2E8F0', padding: 14, borderRadius: 8, alignItems: 'center' },
  requestsText: { color: '#475569', fontWeight: '600' },
  fulfillBtn: { backgroundColor: '#2563EB', padding: 12, borderRadius: 8, alignItems: 'center', marginTop: 10 },
  fulfillBtnText: { color: '#FFFFFF', fontWeight: 'bold' },
});
