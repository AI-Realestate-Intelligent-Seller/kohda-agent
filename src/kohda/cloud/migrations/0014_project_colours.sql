-- The app's colours and font, saved as soon as onboarding has downloaded the code (before the profile is written), so
-- the chat panel looks like the app right away: {found, light, dark, font, note}.
alter table cloud.projects add column if not exists colours jsonb;
