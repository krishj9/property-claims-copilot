import React, { useState } from 'react';
import { View, Text, TouchableOpacity, StyleSheet } from 'react-native';
import { useRouter } from 'expo-router';
import { devSignIn } from '../../api/client';
import { outboxDispatcher } from '../../outbox/dispatcher';

export default function SignInScreen() {
  const router = useRouter();
  const [error, setError] = useState<string | null>(null);

  // Real token from the backend's mock OIDC; tenant/role come from the server-side fixtures.
  const handleDevSignIn = async (tenantId: string, actorId: string) => {
    setError(null);
    try {
      const account = await devSignIn(tenantId, actorId);
      outboxDispatcher.start(account.actorId);
      router.replace('/(app)/(tabs)');
    } catch (e: any) {
      setError(e?.detail || e?.title || 'Sign-in failed. Is the backend running?');
    }
  };

  return (
    <View style={styles.container}>
      <Text style={styles.title}>Claims Copilot</Text>
      <Text style={styles.subtitle}>Select Carrier Account (Dev Auth)</Text>

      <TouchableOpacity
        testID="auth.signin.carrier_a"
        style={[styles.button, styles.carrierA]}
        onPress={() => handleDevSignIn('carrier_a', 'usr_a1_claimant')}
      >
        <Text style={styles.buttonText}>Sign in as Carrier A Claimant (Alice)</Text>
      </TouchableOpacity>

      <TouchableOpacity
        testID="auth.signin.carrier_b"
        style={[styles.button, styles.carrierB]}
        onPress={() => handleDevSignIn('carrier_b', 'usr_b1_claimant')}
      >
        <Text style={styles.buttonText}>Sign in as Carrier B Claimant (Bob)</Text>
      </TouchableOpacity>

      <TouchableOpacity
        testID="auth.signin.adjuster"
        style={[styles.button, styles.adjuster]}
        onPress={() => handleDevSignIn('carrier_a', 'adj_a_staff')}
      >
        <Text style={styles.buttonText}>Sign in as Carrier A Adjuster (Aaron)</Text>
      </TouchableOpacity>
      {error && <Text style={styles.error}>{error}</Text>}
    </View>
  );
}

const styles = StyleSheet.create({
  container: { flex: 1, justifyContent: 'center', alignItems: 'center', padding: 24, backgroundColor: '#F8FAFC' },
  title: { fontSize: 28, fontWeight: 'bold', color: '#0F172A', marginBottom: 8 },
  subtitle: { fontSize: 16, color: '#64748B', marginBottom: 32 },
  button: { width: '100%', padding: 16, borderRadius: 10, marginVertical: 8, alignItems: 'center' },
  carrierA: { backgroundColor: '#1A56DB' },
  carrierB: { backgroundColor: '#0E7490' },
  adjuster: { backgroundColor: '#475569' },
  buttonText: { color: '#FFFFFF', fontSize: 16, fontWeight: '600' },
  error: { color: '#DC2626', marginTop: 16, textAlign: 'center' },
});
