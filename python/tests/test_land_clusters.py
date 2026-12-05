"""scripts/land_clusters: the two prototype lenses on small hand-built graphs.

Needs networkx (not in every local env), so it skips without it.
"""
import os
import sys
import unittest

try:
    import networkx  # noqa: F401
except ImportError:      # pragma: no cover
    networkx = None

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'scripts', 'land_clusters'))


def parcel(acres, canopy=70, frontage=0, adjoins=0, protected=None, thp=10000, road=None, buildings=0):
    return {'acres': acres, 'canopy_pct': canopy, 'building_count': buildings,
            'creek_frontage_m': frontage, 'thp_dist_m': thp,
            'adjoins_protected_m': adjoins, 'adjoins_protected': ['BLM'] if adjoins else [],
            'protected': protected, 'road': road}


def forest_graph():
    """   P1 - P2 - P3 - P4         Q1 - Q2 - Q3
               |
               P5
    X (low canopy) touches P1 and Q1; Y is already protected and touches P4."""
    P = {'P1': parcel(100), 'P2': parcel(100), 'P3': parcel(60), 'P4': parcel(10),
         'P5': parcel(100), 'Q1': parcel(55), 'Q2': parcel(55), 'Q3': parcel(55),
         'X': parcel(40, canopy=20),
         'Y': parcel(200, protected={'protection': 'fee', 'name': 'BLM', 'holder': 'BLM'})}
    edges = [('P1', 'P2'), ('P2', 'P3'), ('P3', 'P4'), ('P2', 'P5'),
             ('Q1', 'Q2'), ('Q2', 'Q3'), ('X', 'P1'), ('X', 'Q1'), ('Y', 'P4')]
    return {'parcels': P, 'parcel_edges': [[a, b, 100] for a, b in edges],
            'fronts': [], 'reaches': {}, 'reach_edges': []}


def creek_graph():
    """Reaches r1 (1000 m) - r2 (300 m) - r3 (1000 m).
    r1: A 600, B 400.  r2: G 300 (low canopy, so a gap).  r3: C 400, D 300, E 300."""
    P = {k: parcel(20) for k in 'ABCDE'}
    P['G'] = parcel(20, canopy=10)
    fronts = [['A', 'r1', 600], ['B', 'r1', 400], ['G', 'r2', 300],
              ['C', 'r3', 400], ['D', 'r3', 300], ['E', 'r3', 300]]
    for pid, _, m in fronts:
        P[pid]['creek_frontage_m'] = m
    return {'parcels': P, 'parcel_edges': [], 'fronts': fronts,
            'reaches': {'r1': {'length_m': 1000, 'name': 'Salmon Creek'},
                        'r2': {'length_m': 300, 'name': 'Salmon Creek'},
                        'r3': {'length_m': 1000, 'name': 'Salmon Creek'}},
            'reach_edges': [['r1', 'r2'], ['r2', 'r3']]}


def bridge_creek_graph():
    """r1 (A) - r2 (M) - r3 (C), each 1000 m and held by one parcel."""
    P = {k: parcel(20, frontage=1000) for k in 'AMC'}
    return {'parcels': P, 'parcel_edges': [],
            'fronts': [['A', 'r1', 1000], ['M', 'r2', 1000], ['C', 'r3', 1000]],
            'reaches': {r: {'length_m': 1000, 'name': None} for r in ('r1', 'r2', 'r3')},
            'reach_edges': [['r1', 'r2'], ['r2', 'r3']]}


@unittest.skipIf(networkx is None, 'networkx not installed')
class TestWorkingForest(unittest.TestCase):
    def setUp(self):
        import lenses
        self.lenses = lenses
        self.graph = forest_graph()
        self.out = lenses.working_forest(self.graph)

    def clusters_by_member(self):
        return {frozenset(c['members']): c for c in self.out['clusters']}

    def test_clusters_are_eligible_and_meet_constraints(self):
        P = self.graph['parcels']
        for c in self.out['clusters']:
            for p in c['members']:
                self.assertTrue(self.lenses.eligibility(p, P, {}, self.lenses.FOREST)[0])
            self.assertTrue(self.lenses.meets(set(c['members']), P, self.lenses.FOREST))
        self.assertEqual(set(self.clusters_by_member()),
                         {frozenset({'P1', 'P2', 'P3', 'P4', 'P5'}), frozenset({'Q1', 'Q2', 'Q3'})})

    def test_keystones(self):
        ks = {p: r['keystone'] for p, r in self.out['parcels'].items() if r['keystone']}
        # P2 splits its cluster into small pieces; P3 only cuts off 10 acres.
        self.assertEqual(ks['P2'], 'bridge')
        self.assertNotIn('P3', ks)
        self.assertNotIn('P1', ks)
        # Any Q leaves 110 acres, under the 150-acre minimum.
        for q in ('Q1', 'Q2', 'Q3'):
            self.assertEqual(ks[q], 'critical')
        # X is not eligible but touches both clusters.
        self.assertEqual(ks['X'], 'gap')
        self.assertNotIn('Y', ks)

    def test_declined_critical_parcel_dissolves_its_cluster(self):
        out = self.lenses.working_forest(self.graph, {'Q2': 'declined'})
        members = [set(c['members']) for c in out['clusters']]
        self.assertNotIn({'Q1', 'Q3'}, members)
        self.assertFalse(any('Q1' in m for m in members))

    def test_reason_numbers_match_totals(self):
        for c in self.out['clusters']:
            acres = sum(self.graph['parcels'][p]['acres'] for p in c['members'])
            self.assertIn(f"{len(c['members'])} forested parcels, {round(acres):,} acres", c['reason'])

    def test_excluded_by_names_the_check(self):
        why = self.out['parcels']
        self.assertEqual(why['X']['excluded_by'], 'canopy_pct 20 not >= 50')
        self.assertEqual(why['Y']['excluded_by'], 'protected')
        out = self.lenses.working_forest(self.graph, {'P1': 'declined'})
        self.assertEqual(out['parcels']['P1']['excluded_by'], 'declined')

    def test_keystones_carry_reasons(self):
        ks = self.out['keystones']
        self.assertIn('splits', ks['P2']['reason'])
        self.assertIn('#', ks['X']['reason'])

    def test_interest_raises_readiness(self):
        out = self.lenses.working_forest(self.graph, {'Q1': 'committed'})
        q = [c for c in out['clusters'] if 'Q1' in c['members']][0]
        base = [c for c in self.out['clusters'] if 'Q1' in c['members']][0]
        self.assertGreater(q['score'], base['score'])


@unittest.skipIf(networkx is None, 'networkx not installed')
class TestRiparianCorridor(unittest.TestCase):
    def setUp(self):
        import lenses
        self.lenses = lenses
        self.graph = creek_graph()
        self.out = lenses.riparian_corridor(self.graph)

    def test_one_corridor_across_the_short_gap(self):
        self.assertEqual(len(self.out['clusters']), 1)
        c = self.out['clusters'][0]
        self.assertEqual(c['members'], ['A', 'B', 'C', 'D', 'E'])
        self.assertEqual(c['gap_reaches'], ['r2'])
        self.assertEqual(c['gaps'], ['G'])
        self.assertEqual(c['corridor_m'], 2000)

    def test_keystones(self):
        ks = {p: r['keystone'] for p, r in self.out['parcels'].items() if r['keystone']}
        # Without A, r1 drops to 40% coverage and 1000 m isn't enough on its own.
        self.assertEqual(ks.get('A'), 'critical')
        self.assertEqual(ks.get('G'), 'gap')
        # r3 stays 70% covered without E.
        self.assertNotIn('E', ks)

    def test_declined_parcel_breaks_the_corridor(self):
        params = dict(self.lenses.RIPARIAN, min_corridor_m=900)
        before = self.lenses.riparian_corridor(self.graph, {}, params)
        after = self.lenses.riparian_corridor(self.graph, {'A': 'declined'}, params)
        self.assertIn('r1', before['clusters'][0]['reaches'])
        self.assertEqual([c['reaches'] for c in after['clusters']], [['r3']])
        self.assertFalse(after['parcels']['A']['eligible'])

    def test_bridge(self):
        params = dict(self.lenses.RIPARIAN, min_parcels=1, min_corridor_m=900)
        out = self.lenses.riparian_corridor(bridge_creek_graph(), {}, params)
        self.assertEqual(out['parcels']['M']['keystone'], 'bridge')

    def test_reason_numbers_match_totals(self):
        c = self.out['clusters'][0]
        self.assertIn(f"5 parcels hold {self.lenses.miles(2000)} mi of Salmon Creek", c['reason'])
        self.assertIn('1 gap parcel (300 m uncovered)', c['reason'])


def road_graph():
    """Road segments (junction names in brackets); exits at [x1] and [x2].

        [x1]-c1-[a]-c2-[b]-c3-[x2]      county road between two exits
                 |
                 p1                     private entrance
                 |
                [c]-p2-[d]  [c]-p3-[e]  two private dead ends behind it

    Parcels: A, B on p2; C on p3; D on c2 (county, two ways out)."""
    def seg(a, b, county, name=None):
        return {'length_m': 500, 'name': name, 'functional': 'Local Roads' if county else 'Private',
                'county': county, 'ends': [a, b]}
    roads = {'c1': seg('x1', 'a', True, 'Salmon Creek Rd'), 'c2': seg('a', 'b', True, 'Salmon Creek Rd'),
             'c3': seg('b', 'x2', True, 'Salmon Creek Rd'), 'p1': seg('a', 'c', False),
             'p2': seg('c', 'd', False), 'p3': seg('c', 'e', False)}
    P = {'A': parcel(20, road='p2', buildings=1), 'B': parcel(20, road='p2'),
         'C': parcel(20, road='p3', buildings=2), 'D': parcel(20, road='c2')}
    return {'parcels': P, 'parcel_edges': [], 'fronts': [], 'reaches': {}, 'reach_edges': [],
            'roads': roads, 'exits': ['x1', 'x2']}


@unittest.skipIf(networkx is None, 'networkx not installed')
class TestSharedEgress(unittest.TestCase):
    def setUp(self):
        import lenses
        self.lenses = lenses
        self.graph = road_graph()

    def test_dominator_chains(self):
        chains = self.lenses.road_dominators(self.graph)
        self.assertEqual(chains['p2'], ['p2', 'p1'])
        self.assertEqual(chains['p1'], ['p1'])
        # A county segment between two exits is dominated by nothing else.
        self.assertEqual(chains['c2'], ['c2'])

    def test_cluster_behind_the_private_entrance(self):
        out = self.lenses.shared_egress(self.graph)
        self.assertEqual(len(out['clusters']), 1)
        c = out['clusters'][0]
        self.assertEqual(c['members'], ['A', 'B', 'C'])
        self.assertEqual(c['entrance'], 'p1')
        self.assertEqual(out['keystones']['p1']['type'], 'bottleneck')
        self.assertIn('3 parcels (3 buildings) get out only through a private road off Salmon Creek Rd',
                      c['reason'])
        self.assertIsNone(out['parcels']['D']['cluster'])

    def test_a_second_way_out_dissolves_it(self):
        self.graph['roads']['p4'] = {'length_m': 500, 'name': None, 'functional': 'Private',
                                     'county': False, 'ends': ['d', 'x2']}
        out = self.lenses.shared_egress(self.graph)
        self.assertEqual(out['clusters'], [])


@unittest.skipIf(networkx is None, 'networkx not installed')
class TestBurnGrazing(unittest.TestCase):
    def test_open_land_only(self):
        import lenses
        graph = forest_graph()
        for pid in ('Q1', 'Q2', 'Q3'):
            graph['parcels'][pid]['canopy_pct'] = 20
        out = lenses.burn_grazing(graph)
        # X (open, 40 acres) touches Q1, so it joins them.
        self.assertEqual([c['members'] for c in out['clusters']], [['Q1', 'Q2', 'Q3', 'X']])
        self.assertTrue(out['parcels']['P1']['excluded_by'].startswith('canopy_pct'))


if __name__ == '__main__':
    unittest.main()
