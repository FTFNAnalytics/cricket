import {
  PostgresCricketRepository,
  SeedCricketRepository,
  type CricketRepository,
} from './repository';

let instance: CricketRepository | null = null;

export function getRepository(): CricketRepository {
  if (!instance) {
    const dbUrl = process.env.DATABASE_URL;
    instance = dbUrl ? new PostgresCricketRepository(dbUrl) : new SeedCricketRepository();
  }
  return instance;
}
