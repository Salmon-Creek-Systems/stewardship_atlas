"""The photo queue (ingest_queue): submit, review, use, discard, email."""
import json
import os
import sys
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))
sys.path.insert(0, os.path.dirname(__file__))

import ingest_queue as iq
from fake_s3 import FakeS3
from photo_fixtures import jpeg

B = 'priv'
CONFIG = {
    'name': 'scvfd', 'email_photo_default_layer': 'photos',
    'dataswale': {
        'bbox': {'north': 41.0, 'south': 39.0, 'east': -123.0, 'west': -125.0},
        'layers': [
            {'name': 'photos', 'geometry_type': 'point'},
            {'name': 'hydrants', 'geometry_type': 'point',
             'editable_columns': [{'name': 'capacity'}]},
            {'name': 'roads', 'geometry_type': 'linestring'}]}}
RECEIVED = '2026-12-20T18:00:00+00:00'


class QueueCase(unittest.TestCase):
    def setUp(self):
        self.s3 = FakeS3()

    def add(self, image=None, **kw):
        args = dict(sender='Crew <crew@example.org>', subject='Locked gate', body_text='')
        args.update(kw)
        return iq.add(self.s3, B, 'scvfd', args.pop('via', iq.EMAIL),
                      image if image is not None else jpeg(40.0, -124.0),
                      args.pop('filename', 'IMG_1.jpg'),
                      args.pop('received_at', RECEIVED), **args)

    def rows(self):
        return iq.listing(self.s3, B, CONFIG)['items']

    def keys(self, state):
        return [k for _, k in self.s3.objects if k.startswith(f'scvfd/ingest/{state}/')]

    def claim(self, item, **kw):
        return iq.claim(self.s3, B, CONFIG, item['id'], 'chief@example.org', **kw)


class TestSubmitting(QueueCase):
    def test_a_photo_waits_in_the_private_bucket(self):
        self.add()
        self.assertEqual({b for b, _ in self.s3.objects}, {B})
        self.assertEqual(iq.count(self.s3, B, 'scvfd'), 1)
        self.assertFalse(any('/staging/' in k for _, k in self.s3.objects))

    def test_location_states(self):
        self.add(jpeg(40.0, -124.0), received_at='2026-12-20T01:00:00+00:00')
        self.add(jpeg(10.0, -124.0), received_at='2026-12-20T02:00:00+00:00')
        self.add(jpeg(), received_at='2026-12-20T03:00:00+00:00')
        self.assertEqual([r['location'] for r in self.rows()], ['inside', 'outside', 'missing'])

    def test_an_unreadable_image_is_queued_without_preview_or_location(self):
        self.add(b'not an image')
        row = self.rows()[0]
        self.assertEqual((row['thumb'], row['location'], row['captured_at']), (None, 'missing', None))

    def test_the_drawn_point_is_only_a_fallback(self):
        a = self.add(jpeg(), fallback=(39.5, -123.5))
        b = self.add(jpeg(40.0, -124.0), fallback=(39.5, -123.5))
        c = self.add(jpeg(), fallback=(None, None))
        self.assertEqual((a['lat'], a['located_by']), (39.5, 'drawn'))
        self.assertEqual((b['lat'], b['located_by']), (40.0, 'photo'))
        self.assertIsNone(c['lat'])

    def test_a_retried_submission_is_queued_once_even_after_a_decision(self):
        item = self.add(submission_id='incoming/abc#1')
        self.add(submission_id='incoming/abc#1')
        self.assertEqual(iq.count(self.s3, B, 'scvfd'), 1)
        iq.discard(self.s3, B, 'scvfd', item['id'], 'me', 'deleted')
        self.add(submission_id='incoming/abc#1')
        self.assertEqual(iq.count(self.s3, B, 'scvfd'), 0)

    def test_filenames_are_safe_in_a_url(self):
        self.assertEqual(iq.safe_filename('../My photo (1).jpg'), 'My_photo_1_.jpg')
        self.assertEqual(iq.safe_filename(''), 'photo.jpg')
        self.assertNotEqual(iq.safe_filename('item.json'), 'item.json')

    def test_capture_time_prefers_the_shutter_and_needs_no_gps(self):
        a = self.add(jpeg(taken='2026:03:01 10:00:00', edited='2026:04:01 10:00:00'))
        b = self.add(jpeg(edited='2026:04:01 10:00:00'))
        self.assertEqual(a['captured_at'], '2026-03-01T10:00:00')
        self.assertEqual(b['captured_at'], '2026-04-01T10:00:00')


class TestProposals(QueueCase):
    def layer(self, **kw):
        return iq.proposed(CONFIG, self.add(**kw))['layer']

    def test_from_the_email(self):
        self.assertEqual(self.layer(body_text='hydrants\ncapacity: 500'), 'hydrants')
        self.assertEqual(self.layer(body_text='layer: hydrants'), 'hydrants')
        self.assertEqual(self.layer(body_text='hello'), 'photos')

    def test_never_a_line_layer(self):
        self.assertEqual(self.layer(body_text='layer: roads'), 'photos')

    def test_none_when_the_default_is_not_a_point_layer(self):
        config = dict(CONFIG, email_photo_default_layer='roads')
        self.assertIsNone(iq.proposed(config, self.add())['layer'])

    def test_a_web_upload_keeps_its_own(self):
        item = self.add(via=iq.WEB, title='IMG_1', layer='hydrants')
        self.assertEqual(iq.proposed(CONFIG, item), {'title': 'IMG_1', 'layer': 'hydrants'})


class TestUsing(QueueCase):
    def test_defaults_are_the_proposal(self):
        params = self.claim(self.add())
        self.assertEqual((params['title'], params['layer'], params['lat'], params['located_by']),
                         ('Locked gate', 'photos', 40.0, 'photo'))

    def test_the_admins_changes_win(self):
        params = self.claim(self.add(), title='New', layer='hydrants', lat=39.9, lon=-123.9)
        self.assertEqual((params['title'], params['layer'], params['lat'], params['located_by']),
                         ('New', 'hydrants', 39.9, 'admin'))

    def test_a_missing_location_must_be_set(self):
        item = self.add(jpeg())
        with self.assertRaises(iq.QueueError):
            self.claim(item)
        self.assertFalse(self.rows()[0]['adding'])
        self.assertEqual(self.claim(item, lat=40.0, lon=-124.0)['located_by'], 'admin')

    def test_bad_choices_are_refused(self):
        item = self.add()
        for kw in ({'layer': 'roads'}, {'layer': 'nope'}, {'lat': 95.0, 'lon': 0.0}, {'lat': 40.0}):
            with self.assertRaises(iq.QueueError):
                self.claim(item, **kw)

    def test_a_second_use_is_refused_until_the_claim_goes_stale(self):
        item = self.add()
        self.claim(item)
        with self.assertRaises(iq.QueueError) as cm:
            self.claim(item)
        self.assertEqual(cm.exception.status, 409)
        stored = iq.get(self.s3, B, 'scvfd', item['id'])
        stored['claim']['at'] = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
        iq._write(self.s3, B, iq.PENDING, stored)
        self.claim(item)

    def test_two_admins_at_once_one_wins(self):
        item = self.add()
        real, other = self.s3.get_object, []

        def racing(Bucket, Key):
            found = real(Bucket=Bucket, Key=Key)
            if not other:
                other.append(1)
                self.claim(item)          # lands between our read and our write
            return found
        self.s3.get_object = racing
        with self.assertRaises(iq.QueueError) as cm:
            self.claim(item)
        self.assertEqual(cm.exception.status, 409)

    def test_a_photo_being_added_cannot_be_deleted_or_sent_back(self):
        item = self.add()
        self.claim(item)
        ses = MagicMock()
        with self.assertRaises(iq.QueueError):
            iq.discard(self.s3, B, 'scvfd', item['id'], 'me', 'deleted')
        with self.assertRaises(iq.QueueError):
            iq.email_sender(ses, self.s3, B, 'scvfd', item['id'], 'me', 's', 'b')
        ses.send_email.assert_not_called()

    def test_release_puts_it_back_with_the_reason(self):
        item = self.add()
        self.claim(item)
        iq.release(self.s3, B, 'scvfd', item['id'], 'Not added: boom')
        row = self.rows()[0]
        self.assertEqual((row['adding'], row['error']), (False, 'Not added: boom'))

    def test_the_feature_reads_the_body_against_the_chosen_layer(self):
        item = self.add(jpeg(40.0, -124.0, taken='2026:03:01 10:00:00'), body_text='capacity: 500')
        feature = iq.build_feature(CONFIG, item, self.claim(item, layer='hydrants'), 'http://x')
        p = feature['properties']
        self.assertEqual((p['capacity'], p['name'], p['timestamp'], p['ingest_id']),
                         ('500', 'Locked gate', '2026-03-01T10:00:00', item['id']))
        self.assertEqual(list(feature['geometry']['coordinates']), [-124.0, 40.0])

    def test_a_web_uploads_feature_does_not_name_the_member(self):
        item = self.add(via=iq.WEB, sender='member@example.org', title='t', layer='photos')
        feature = iq.build_feature(CONFIG, item, self.claim(item), 'http://x')
        self.assertNotIn('member@example.org', json.dumps(feature))

    def test_photos_of_one_email_get_different_public_urls(self):
        a, b = self.add(filename='image0.jpeg'), self.add(filename='image0.jpeg')
        self.assertNotEqual(iq.public_photo_key(a), iq.public_photo_key(b))


class TestDiscarding(QueueCase):
    def test_the_photo_and_who_did_it_are_kept(self):
        item = self.add()
        iq.discard(self.s3, B, 'scvfd', item['id'], 'chief@example.org', 'deleted')
        self.assertEqual(self.keys('pending'), [])
        self.assertEqual(len(self.keys('discarded')), 2)
        kept = json.loads(self.s3.objects[(B, iq.item_key('scvfd', 'discarded', item['id']))]['body'])
        self.assertEqual(kept['discarded']['by'], 'chief@example.org')

    def test_a_decided_item_is_a_404(self):
        item = self.add()
        iq.discard(self.s3, B, 'scvfd', item['id'], 'me', 'deleted')
        for bad in (item['id'], '../../x', ''):
            with self.assertRaises(iq.QueueError) as cm:
                iq.discard(self.s3, B, 'scvfd', bad, 'me', 'deleted')
            self.assertEqual(cm.exception.status, 404)


class TestEmailing(QueueCase):
    def send(self, item, ses, subject='Hello\r\nBcc: x@y.z', body='Text'):
        return iq.email_sender(ses, self.s3, B, 'scvfd', item['id'], 'me', subject, body)

    def test_sends_to_the_bare_address_then_discards(self):
        ses, item = MagicMock(), self.add(jpeg())
        self.assertEqual(self.send(item, ses), 'crew@example.org')
        kwargs = ses.send_email.call_args.kwargs
        self.assertEqual(kwargs['Source'], 'scvfd@fireatlas.org')
        self.assertEqual(kwargs['Destination'], {'ToAddresses': ['crew@example.org']})
        self.assertNotIn('\n', kwargs['Message']['Subject']['Data'])
        self.assertEqual((iq.count(self.s3, B, 'scvfd'), len(self.keys('discarded'))), (0, 2))

    def test_a_failed_send_keeps_the_photo_queued(self):
        ses, item = MagicMock(), self.add()
        ses.send_email.side_effect = RuntimeError('no')
        with self.assertRaises(iq.QueueError):
            self.send(item, ses)
        self.assertEqual(iq.count(self.s3, B, 'scvfd'), 1)

    def test_no_address_or_no_text_is_refused(self):
        ses = MagicMock()
        with self.assertRaises(iq.QueueError):
            self.send(self.add(sender='unknown'), ses)
        with self.assertRaises(iq.QueueError):
            self.send(self.add(), ses, body='  ')
        ses.send_email.assert_not_called()

    def test_the_starting_texts(self):
        emails = iq.listing(self.s3, B, CONFIG)['emails']
        self.assertEqual(emails['resubmit']['subject'], 'Please resubmit your Atlas Geophoto')
        self.assertIn('scvfd@fireatlas.org', emails['no_location']['body'])


if __name__ == '__main__':
    unittest.main()
