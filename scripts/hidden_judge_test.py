from fastapi.testclient import TestClient
from app.main import app

client = TestClient(app)


def push(scope, cid, payload):
    r = client.post('/v1/context', json={'scope': scope, 'context_id': cid, 'version': 1, 'payload': payload})
    assert r.status_code == 200, r.text


push('category', 'salons', {
    'slug': 'salons',
    'voice': {'tone': 'warm_practical', 'taboos': ['guaranteed']},
    'peer_stats': {'avg_ctr': 0.041}
})
push('merchant', 'm_hidden', {
    'merchant_id': 'm_hidden', 'category_slug': 'salons',
    'identity': {'name': 'Glow Studio', 'locality': 'Saket', 'languages': ['en', 'hi']},
    'performance': {'views': 1800, 'ctr': 0.028},
    'offers': [{'id': 'o1', 'title': 'Hair Spa @ ₹699', 'status': 'active'}]
})
push('trigger', 'trg_hidden', {
    'id': 'trg_hidden', 'scope': 'merchant', 'kind': 'competitor_offer_spike',
    'merchant_id': 'm_hidden',
    'payload': {'nearby_discount_avg': '18%', 'merchant_weekday_discount': '10%', 'window': 'weekday'},
    'urgency': 3, 'suppression_key': 'hidden:saket:weekday'
})

r = client.post('/v1/tick', json={'now': '2026-09-27T10:00:00Z', 'available_triggers': ['trg_hidden']})
assert r.status_code == 200, r.text
data = r.json()
assert len(data['actions']) == 1, data
a = data['actions'][0]
assert '18%' in a['body'] and '10%' in a['body'], a
assert a['body'].count('?') <= 1, a
print('HIDDEN TRIGGER TEST PASSED')
print(a['body'])

conv = a['conversation_id']
r2 = client.post('/v1/reply', json={
    'conversation_id': conv, 'merchant_id': 'm_hidden', 'customer_id': None,
    'from_role': 'merchant', 'message': 'haan kar do', 'received_at': '2026-09-27T10:01:00Z', 'turn_number': 2
})
assert r2.status_code == 200, r2.text
assert r2.json()['action'] == 'send', r2.json()
print('REPLY TEST PASSED')
print(r2.json()['body'])
