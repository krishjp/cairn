import React from 'react';
import { type LegalSection, LegalPage } from '../components/LegalPage';
import { CONTACT_EMAIL } from '../constants/Legal';

const SECTIONS: LegalSection[] = [
  {
    title: 'Agreement',
    paragraphs: [
      'Ometto is run by Krish Patel. By creating an account or using Ometto you agree to these terms and to the privacy policy. If you don’t agree, don’t use it.',
      'You must be at least 13. If you are under the age of majority where you live, a parent or guardian must agree for you.',
    ],
  },
  {
    title: 'Hiking is at your own risk',
    paragraphs: [
      'Trail lines, lengths, climbs, maps, closures, notices, and reviews can be wrong or out of date. Ometto is not a navigation or safety service and does not contact emergency services.',
      'Check conditions and closures with whoever manages the land, obey signs and laws, carry a map and supplies, and turn back when in doubt. You are responsible for your own safety and choices.',
    ],
  },
  {
    title: 'What you post',
    paragraphs: [
      'Your reviews, photos, names, and tracks stay yours. You give us a free, worldwide permission to store, copy, resize, and show them so that Ometto can work, to the people your settings allow. It ends when you delete them, except for copies in backups.',
      'Only post what you have the right to post.',
    ],
  },
  {
    title: 'Rules',
    paragraphs: [
      'There is no tolerance for objectionable content or abusive behaviour. Don’t post anything hateful, harassing, threatening, sexually explicit, violent, illegal, or misleading in a way that could hurt someone. Don’t share other people’s private information, pretend to be someone else, send spam, or try to break or overload the service.',
      'Don’t post directions that send people onto closed or private land, or anywhere dangerous.',
    ],
  },
  {
    title: 'Reporting and blocking',
    paragraphs: [
      'You can report a hike, review, or profile from its “…” menu, and block a hiker there too. We aim to look at reports within 24 hours. We may remove content and close accounts that break these terms, without notice.',
      `To appeal, or to report anything else, write to ${CONTACT_EMAIL}.`,
    ],
  },
  {
    title: 'Your account',
    paragraphs: ['Keep your email account, and any Google or Apple account you use here, secure, since they sign you in. You can delete your account in Settings at any time.'],
  },
  {
    title: 'Maps and trail data',
    paragraphs: ['Maps, trail data, photos, and descriptions from others keep their own licenses, listed under Credits.'],
  },
  {
    title: 'No warranty',
    paragraphs: [
      'Ometto is provided as is, without warranties of any kind, and may change, break, or stop. As far as the law allows, we are not liable for indirect losses, or for injury, loss, or damage arising from a hike or from relying on anything shown in Ometto. Nothing here limits a right you have that can’t be limited by agreement.',
    ],
  },
  {
    title: 'Changes',
    paragraphs: ['If these terms change, we will update this page and the date on it. Using Ometto afterwards means you agree.'],
  },
  {
    title: 'Contact',
    paragraphs: [`Questions about these terms: ${CONTACT_EMAIL}.`],
  },
];

export default function TermsScreen() {
  return <LegalPage word="terms" definition="The rules for using Ometto." title="Terms of Use" sections={SECTIONS} />;
}
