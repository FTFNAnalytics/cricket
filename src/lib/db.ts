import {
  PostgresCricketRepository,
  SeedCricketRepository,
  type CricketRepository,
} from './repository';

let instance: CricketRepository | null = null;

export function createRepository(databaseUrl?: string): CricketRepository {
  const url = (databaseUrl ?? process.env.DATABASE_URL ?? '').trim();
  return url.length > 0 ? new PostgresCricketRepository(url) : new SeedCricketRepository();
}

export function getRepository(): CricketRepository {
  if (!instance) {
    instance = createRepository();
  }
  return instance;
}

export function resetRepository(): void {
  instance = null;
}
