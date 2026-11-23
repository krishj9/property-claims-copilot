import React, { useEffect, useState } from 'react';
import { View, Text, TouchableOpacity, FlatList, StyleSheet } from 'react-native';
import { useRouter } from 'expo-router';
import { useQuery } from '@tanstack/react-query';
import { apiClient, getCurrentAccount, clearAuthToken, CurrentAccount } from '../../../api/client';
import { getAccountOutboxItems, OutboxRow } from '../../../outbox/db';
import { outboxDispatcher } from '../../../outbox/dispatcher';
import { Claim } from '../../../api/generated/client';

export default function DashboardScreen() {
  const router = useRouter();
  const [account, setAccount] = useState<CurrentAccount | null>(null);
  const [outboxItems, setOutboxItems] = useState<OutboxRow[]>([]);

  useEffect(() => {
    async function load() {
      const acc = await getCurrentAccount();
      setAccount(acc);
      if (acc) {
        const items = await getAccountOutboxItems(acc.actorId);
        setOutboxItems(items);
      }
    }
    load();
  }, []);

  const { data: claimsData, refetch } = useQuery({
    queryKey: ['claims', account?.actorId],
    queryFn: () => apiClient.listClaims(),
    enabled: !!account,
  });

  const handleSignOut = async () => {
    outboxDispatcher.stop();
    await clearAuthToken();
    router.replace('/(auth)/sign-in');
  };

  return (
    <View style={styles.container}>
      <View style={styles.header}>
        <View>
          <Text style={styles.welcome}>Welcome back,</Text>
          <Text style={styles.accountName}>{account?.name || 'Policyholder'}</Text>
          <Text style={styles.tenant}>Carrier: {account?.tenantId}</Text>
        </View>
        <TouchableOpacity onPress={handleSignOut} style={styles.signOutBtn}>
          <Text style={styles.signOutText}>Sign Out</Text>
        </TouchableOpacity>
      </View>

      <TouchableOpacity
        testID="home.report"
        style={styles.reportButton}
        onPress={() => router.push('/(app)/claims/new')}
      >
        <Text style={styles.reportButtonText}>+ Report a New Loss</Text>
      </TouchableOpacity>

      {/* Outbox Queued Locally section */}
      {outboxItems.length > 0 && (
        <View style={styles.section}>
          <Text style={styles.sectionTitle}>Queued Locally (Offline Outbox)</Text>
          {outboxItems.map((item) => (
            <View key={item.id} style={styles.outboxCard} testID={`submit.queued.${item.id}`}>
              <Text style={styles.outboxKind}>{item.kind}</Text>
              <Text style={styles.outboxStatus}>Status: {item.status}</Text>
              <Text style={styles.outboxDate}>{item.created_at}</Text>
            </View>
          ))}
        </View>
      )}

      {/* Active claims from server */}
      <View style={[styles.section, { flex: 1 }]}>
        <Text style={styles.sectionTitle}>Your Claims</Text>
        <FlatList
          data={claimsData?.items || []}
          keyExtractor={(item: Claim) => item.claimId}
          renderItem={({ item }: { item: Claim }) => (
            <TouchableOpacity
              style={styles.claimCard}
              onPress={() => router.push(`/(app)/claims/${item.claimId}`)}
            >
              <Text style={styles.claimRef}>{item.claimReference}</Text>
              <Text style={styles.claimStatus}>Status: {item.status}</Text>
              <Text style={styles.claimDate}>{item.createdAt}</Text>
            </TouchableOpacity>
          )}
          ListEmptyComponent={
            <Text style={styles.emptyText}>No claims submitted yet.</Text>
          }
        />
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  container: { flex: 1, backgroundColor: '#F8FAFC', padding: 16 },
  header: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', marginBottom: 20 },
  welcome: { fontSize: 14, color: '#64748B' },
  accountName: { fontSize: 20, fontWeight: 'bold', color: '#0F172A' },
  tenant: { fontSize: 12, color: '#94A3B8' },
  signOutBtn: { padding: 8, backgroundColor: '#E2E8F0', borderRadius: 6 },
  signOutText: { fontSize: 12, color: '#475569' },
  reportButton: { backgroundColor: '#1A56DB', padding: 16, borderRadius: 10, alignItems: 'center', marginBottom: 24 },
  reportButtonText: { color: '#FFF', fontSize: 16, fontWeight: 'bold' },
  section: { marginBottom: 16 },
  sectionTitle: { fontSize: 18, fontWeight: 'bold', color: '#1E293B', marginBottom: 10 },
  outboxCard: { backgroundColor: '#FEF3C7', padding: 12, borderRadius: 8, marginBottom: 8, borderWidth: 1, borderColor: '#F59E0B' },
  outboxKind: { fontWeight: 'bold', color: '#92400E' },
  outboxStatus: { fontSize: 12, color: '#B45309' },
  outboxDate: { fontSize: 10, color: '#78350F' },
  claimCard: { backgroundColor: '#FFF', padding: 14, borderRadius: 8, marginBottom: 10, borderWidth: 1, borderColor: '#E2E8F0' },
  claimRef: { fontSize: 16, fontWeight: 'bold', color: '#0F172A' },
  claimStatus: { fontSize: 13, color: '#2563EB', marginTop: 4 },
  claimDate: { fontSize: 11, color: '#94A3B8', marginTop: 2 },
  emptyText: { color: '#94A3B8', textAlign: 'center', marginTop: 20 },
});
