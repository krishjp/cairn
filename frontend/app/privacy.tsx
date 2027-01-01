import React from 'react';
import { type LegalSection, LegalPage } from '../components/LegalPage';
import { CONTACT_EMAIL } from '../constants/Legal';

/** Each part says what the app and server do now. Change it when they do. */
const SECTIONS: LegalSection[] = [
  {
    title: 'Who we are',
    paragraphs: [`Ometto is run by Krish Patel. For any question or request about your information, write to ${CONTACT_EMAIL}.`],
  },
  {
    title: 'What we collect',
    paragraphs: [
      'Account: your email address, your name and username, and your profile photo if you add one.',
      'Google and Apple: if you sign in with one of them, it gives us an ID for you, and your email address and name if you share them. We never see your password. From Apple we also keep an encrypted token, which we use only to end its access when you delete your account.',
      "Hikes: the hikes you log, record, or import, including their routes, times, distances, and notes.",
      'Reviews: your ratings, comparisons, written reviews, and photos.',
      'People and lists: who you follow and who follows you, who you block, saved trails, and trail names you suggest.',
      'Reports: what you report, and why.',
      'Sign-in protection: when a sign-in email is requested, we keep the address and a scrambled form of the network address it came from, to stop abuse. These records are removed after about 48 hours.',
    ],
  },
  {
    title: 'Location',
    paragraphs: [
      'When you record a hike, the app uses your location, including while the screen is locked. The recording stays on your phone or iPad until you add it to your hikes or export it.',
      'When you open Explore, the app uses your location, rounded to about 10 km, to start the map near you. Only the map area on the screen goes to our server and the map providers below. You can say no, or turn this off in your device or browser settings.',
      'When you add a recording or upload a GPX file, the whole track and its times are stored on our server.',
    ],
  },
  {
    title: 'Photos',
    paragraphs: [
      'The app only gets the photos you choose. Before saving a copy, we remove the information your camera wrote into the file. If a review photo records where it was taken, and that place is on the trail, we keep the place so the photo can be shown there.',
    ],
  },
  {
    title: 'What other people can see',
    paragraphs: [
      'Your name, username, and profile photo are visible to other hikers.',
      'Ratings, reviews, and review photos are public unless they are marked private. A private one is shown only to friends: followers you have approved, or people you follow back. A public photo may be chosen as a trail’s cover.',
      'People who can see a hike can see when you hiked it, how far and how long, and the part of your track along the trail. Your track before you first reach the trail and after you last leave it is not shown to them.',
      'A private account means people must ask to follow you. It does not by itself make reviews you already published private.',
    ],
  },
  {
    title: 'How we use it',
    paragraphs: [
      'To run your account, keep your hike history, match hikes to trails, work out rankings, show your reviews to the people described above, and protect the service from abuse.',
      'We do not sell your information, show ads, or track you across other apps and websites. The app has no advertising or analytics tools.',
    ],
  },
  {
    title: 'Companies that help run Ometto',
    paragraphs: [
      'Resend delivers our sign-in emails, so it receives your email address.',
      'Google or Apple checks who you are if you choose to sign in with it, so it knows that you use Ometto. We send it nothing about your hikes.',
      'Cloudflare carries traffic to our website and server, so it processes your network address and what you send and receive.',
      'If your recording has a gap and you ask to name it as a new route, our server asks an OpenStreetMap query service (Overpass) for the paths around the gap. It receives that map area, not your name, account, or the rest of your track.',
      'Maps and trail pictures are loaded straight from OpenFreeMap, Amazon Web Services (terrain tiles), Wikimedia, and the U.S. Geological Survey (satellite and topographic maps, once you open the map choices on the Explore map). They receive your network address and which map areas or pictures you ask for.',
      'We may also disclose information if the law requires it.',
    ],
  },
  {
    title: 'Kept on your device',
    paragraphs: [
      'The app keeps your sign-in, recordings, saved maps, and some pages and photos on your device so it works without a connection. We do not use advertising or tracking cookies.',
    ],
  },
  {
    title: 'How long we keep it, and your choices',
    paragraphs: [
      'We keep your information until you delete it or your account. A report is kept until we have answered it.',
      'In Settings you can download your data and delete your account. Deleting your account removes your profile, hikes, reviews, photos, and follows from our database. Trails stay. Backup copies can hold deleted information until they are replaced or removed.',
      'Recordings and files on your own device or that you exported are yours to delete.',
      `Depending on where you live, you may have the right to see, correct, delete, or move your information, or to object to how it is used. Write to ${CONTACT_EMAIL}. You can also complain to your local data protection authority.`,
    ],
  },
  {
    title: 'Children',
    paragraphs: ['Ometto is not meant for children under 13, and we do not knowingly collect their information.'],
  },
  {
    title: 'Changes',
    paragraphs: ['If this policy changes, we will update this page and the date on it.'],
  },
];

export default function PrivacyScreen() {
  return <LegalPage word="privacy" definition="What Ometto keeps, and who sees it." title="Privacy Policy" sections={SECTIONS} />;
}
