import React, { useEffect, useState } from 'react';
import { Stack, useRouter, useSegments } from 'expo-router';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { getCurrentAccount, subscribeAuth } from '../api/client';
import { outboxDispatcher } from '../outbox/dispatcher';

const queryClient = new QueryClient();

export default function RootLayout() {
  const [isAuthenticated, setIsAuthenticated] = useState<boolean | null>(null);
  const segments = useSegments();
  const router = useRouter();

  useEffect(() => {
    async function checkAuth() {
      const account = await getCurrentAccount();
      if (account) {
        setIsAuthenticated(true);
        outboxDispatcher.start(account.actorId);
      } else {
        setIsAuthenticated(false);
        outboxDispatcher.stop();
      }
    }
    checkAuth();

    const unsubscribe = subscribeAuth((account) => {
      if (account) {
        setIsAuthenticated(true);
        outboxDispatcher.start(account.actorId);
      } else {
        setIsAuthenticated(false);
        outboxDispatcher.stop();
      }
    });

    return () => unsubscribe();
  }, []);

  useEffect(() => {
    if (isAuthenticated === null) return;
    const inAuthGroup = segments[0] === '(auth)';
    if (!isAuthenticated && !inAuthGroup) {
      router.replace('/(auth)/sign-in');
    } else if (isAuthenticated && inAuthGroup) {
      router.replace('/(app)/(tabs)');
    }
  }, [isAuthenticated, segments]);

  return (
    <QueryClientProvider client={queryClient}>
      <Stack screenOptions={{ headerShown: false }}>
        <Stack.Screen name="(auth)/sign-in" />
        <Stack.Screen name="(app)/(tabs)/index" options={{ title: 'Home' }} />
        <Stack.Screen name="(app)/claims/new" options={{ presentation: 'modal', title: 'Report Loss' }} />
        <Stack.Screen name="(app)/claims/[id]/chat" options={{ title: 'Intake Assistant' }} />
        <Stack.Screen name="(app)/claims/[id]/evidence" options={{ title: 'Evidence' }} />
        <Stack.Screen name="(app)/claims/[id]/index" options={{ title: 'Claim Status' }} />
        <Stack.Screen name="(app)/claims/[id]/outcome" options={{ title: 'Resolution' }} />
      </Stack>
    </QueryClientProvider>
  );
}
