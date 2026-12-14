"""Local persistence, two-point calibration and experimental pattern matching."""
import json
import math
import sqlite3
import statistics
import time
from contextlib import contextmanager
from pathlib import Path

FINGERS = ('index', 'middle', 'ring', 'pinky')
MIN_ADC_SPAN = 1


def finite(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError('Expected a finite number')
    return float(value)


def angle(raw, calibration):
    r0, r1, a0, a1 = map(finite, calibration)
    if abs(r1 - r0) < MIN_ADC_SPAN or not 0 <= a0 < a1 <= 180:
        raise ValueError('Straight and curl must have different ADC readings (at least 1 count), with valid reference angles')
    estimate = a0 + (finite(raw) - r0) * (a1 - a0) / (r1 - r0)
    return round(max(a0, min(a1, estimate)), 2)


def features(samples):
    if len(samples) < 50 or samples[-1]['t'] - samples[0]['t'] < 5:
        raise ValueError('Record at least 50 readings over at least 5 seconds')
    result = []
    for i in range(4):
        values = [s['raw'][i] / 4095 for s in samples]
        result.extend((statistics.mean(values), statistics.pstdev(values), min(values), max(values)))
    return result


class Engine:
    def __init__(self, path):
        self.path = str(path)
        with self.db() as db:
            db.executescript('''CREATE TABLE IF NOT EXISTS profiles
                (id INTEGER PRIMARY KEY, name TEXT NOT NULL, calibration TEXT, limits TEXT, curl TEXT);
                CREATE TABLE IF NOT EXISTS sessions
                (id INTEGER PRIMARY KEY, profile_id INTEGER NOT NULL REFERENCES profiles(id),
                 created REAL NOT NULL, samples TEXT NOT NULL, features TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS range_practices
                (id INTEGER PRIMARY KEY, profile_id INTEGER NOT NULL REFERENCES profiles(id),
                 created REAL NOT NULL, source TEXT NOT NULL, calibration TEXT NOT NULL,
                 minimums TEXT NOT NULL, maximums TEXT NOT NULL, sample_count INTEGER NOT NULL);
            ''')
            if 'curl' not in {row['name'] for row in db.execute('PRAGMA table_info(profiles)')}:
                db.execute('ALTER TABLE profiles ADD COLUMN curl TEXT')
            if 'quality' not in {row['name'] for row in db.execute('PRAGMA table_info(profiles)')}:
                db.execute('ALTER TABLE profiles ADD COLUMN quality TEXT')
            if 'quality_warning' not in {row['name'] for row in db.execute('PRAGMA table_info(sessions)')}:
                db.execute('ALTER TABLE sessions ADD COLUMN quality_warning TEXT')
            if 'exercise_mode' not in {row['name'] for row in db.execute('PRAGMA table_info(range_practices)')}:
                db.execute("ALTER TABLE range_practices ADD COLUMN exercise_mode TEXT NOT NULL DEFAULT 'passive'")

    @contextmanager
    def db(self):
        db = sqlite3.connect(self.path)
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA foreign_keys=ON')
        try:
            with db:
                yield db
        finally:
            db.close()

    def profiles(self):
        with self.db() as db:
            return [dict(r) for r in db.execute('SELECT id,name FROM profiles')]

    def profile(self, pid):
        with self.db() as db:
            row = db.execute('SELECT * FROM profiles WHERE id=?', (pid,)).fetchone()
        if row is None:
            raise ValueError('Unknown profile')
        result = dict(row)
        for key in ('calibration', 'limits', 'curl', 'quality'):
            result[key] = json.loads(result[key]) if result[key] else None
        return result

    def create(self, name):
        if not isinstance(name, str) or not 1 <= len(name.strip()) <= 80:
            raise ValueError('Name must have 1–80 characters')
        with self.db() as db:
            return db.execute('INSERT INTO profiles(name) VALUES (?)', (name.strip(),)).lastrowid

    def configure(self, pid, calibration=None, limits=None):
        self.profile(pid)
        if calibration is not None:
            if not isinstance(calibration, list) or len(calibration) != 4:
                raise ValueError('Provide four [raw_open, raw_bent, measured_open_deg, measured_bent_deg] arrays')
            for c in calibration:
                if len(c) != 4 or any(not 0 <= finite(r) <= 4095 for r in c[:2]):
                    raise ValueError('Invalid calibration')
                angle(c[0], c)
        if limits is not None:
            if len(limits) != 4 or any(not 0 <= finite(x) <= 180 for x in limits):
                raise ValueError('Provide four approved maximum angles in degrees')
        with self.db() as db:
            if calibration is not None:
                db.execute('UPDATE profiles SET calibration=? WHERE id=?', (json.dumps(calibration), pid))
            if limits is not None:
                db.execute('UPDATE profiles SET limits=? WHERE id=?', (json.dumps(limits), pid))

    def angles(self, pid, raw):
        calibration = self.profile(pid)['calibration']
        return [angle(r, c) if c else None for r, c in zip(raw, calibration)] if calibration else None

    def curl_percent(self, pid, raw):
        endpoints = self.profile(pid)['curl']
        return [angle(r, [pair[0], pair[1], 0, 100]) if pair else None for r,pair in zip(raw, endpoints)] if endpoints else None

    def relative_values(self, pid, raw, baseline):
        """Signed change since connection, using saved slopes without changing them."""
        profile = self.profile(pid)
        calibration, endpoints = profile['calibration'], profile['curl']
        angles = [round((r-base)*(c[3]-c[2])/(c[1]-c[0]), 2) if c else None
                  for r,base,c in zip(raw,baseline,calibration)] if calibration else None
        curl = [round(100*(r-base)/(pair[1]-pair[0]), 2) if pair else None for r,base,pair in zip(raw,baseline,endpoints)] if endpoints else None
        return angles, curl

    def save_calibration(self, pid, open_poses, bent_poses):
        previous = self.profile(pid)
        endpoints, calibrated, quality = [], [], []
        accepted = 0
        for i in range(4):
            if i not in open_poses or i not in bent_poses:
                endpoints.append(previous['curl'][i] if previous['curl'] else None)
                calibrated.append(previous['calibration'][i] if previous['calibration'] else None)
                prior=previous['curl'][i] if previous['curl'] else None
                quality.append(previous['quality'][i] if previous['quality'] else
                               {'finger':FINGERS[i], 'usable':bool(prior), 'span_adc':abs(prior[1]-prior[0]) if prior else 0,
                                'reason':'Previously calibrated' if prior else 'Not captured yet'})
                continue
            r0, a0 = open_poses[i][:2]
            r1, a1 = bent_poses[i][:2]
            noise = max(open_poses[i][2] if len(open_poses[i]) > 2 else 0,
                        bent_poses[i][2] if len(bent_poses[i]) > 2 else 0)
            span = abs(r1-r0)
            required = MIN_ADC_SPAN
            rail = min(r0,r1) <= 1 or max(r0,r1) >= 4094
            usable = span >= required
            warnings = []
            if rail: warnings.append('Endpoint near ADC limit')
            if noise and span < 4*noise: warnings.append('Noise is large compared with this range')
            if span < 30: warnings.append('Small range; percentage steps may be coarse')
            reason = ('Straight and curl are identical; recapture this finger' if not usable else
                      '; '.join(warnings) or 'Ready')
            quality.append({'finger':FINGERS[i], 'open_raw':r0, 'curl_raw':r1,
                            'span_adc':span, 'noise_adc':round(noise,2), 'required_span_adc':required,
                            'usable':usable, 'reason':reason, 'low_confidence':bool(warnings)})
            if not usable:
                endpoints.append(None); calibrated.append(None)
                continue
            endpoints.append([r0, r1])
            accepted += 1
            if a1 is None:
                calibrated.append(None)
            else:
                c = [r0, r1, a0, a1]
                angle(r0, c)
                calibrated.append(c)
        if not accepted:
            detail='; '.join(f"{item['finger'].title()}: {item['reason']}" for item in quality)
            raise ValueError('No different straight/curl values captured. '+detail)
        with self.db() as db:
            db.execute('UPDATE profiles SET curl=?,calibration=?,quality=? WHERE id=?',
                       (json.dumps(endpoints), json.dumps(calibrated), json.dumps(quality), pid))
        return quality

    def save_range_practice(self, pid, minimums, maximums, source, sample_count, calibration, exercise_mode='passive'):
        profile = self.profile(pid)
        if exercise_mode not in ('passive', 'bench_follow') or (exercise_mode == 'bench_follow' and source == 'Demo'):
            raise ValueError('Invalid exercise mode for this connection')
        if source not in ('Demo', 'USB', 'Wi-Fi'):
            raise ValueError('Choose a valid connection before saving practice')
        if not isinstance(sample_count, int) or isinstance(sample_count, bool) or sample_count < 2:
            raise ValueError('Practice needs at least two readings')
        if not profile['curl'] or calibration != profile['curl']:
            raise ValueError('Calibration changed; start a new practice')
        if not isinstance(minimums, list) or not isinstance(maximums, list) or len(minimums) != 4 or len(maximums) != 4:
            raise ValueError('Practice must contain four finger ranges')
        valid = 0
        for i, (lo, hi) in enumerate(zip(minimums, maximums)):
            if lo is None and hi is None:
                continue
            if not profile['curl'][i] or lo is None or hi is None or not 0 <= finite(lo) <= finite(hi) <= 100:
                raise ValueError('Invalid calibrated practice range')
            valid += 1
        if not valid:
            raise ValueError('Practice has no calibrated readings')
        with self.db() as db:
            return db.execute('INSERT INTO range_practices(profile_id,created,source,calibration,minimums,maximums,sample_count,exercise_mode) VALUES (?,?,?,?,?,?,?,?)',
                              (pid,time.time(),source,json.dumps(calibration),json.dumps(minimums),json.dumps(maximums),sample_count,exercise_mode)).lastrowid

    def range_practices(self, pid):
        current = self.profile(pid)['curl']
        with self.db() as db:
            rows = [dict(row) for row in db.execute('SELECT * FROM range_practices WHERE profile_id=? ORDER BY id DESC LIMIT 20', (pid,))]
        for row in rows:
            for key in ('calibration', 'minimums', 'maximums'):
                row[key] = json.loads(row[key])
            row['same_calibration'] = row['calibration'] == current
        return rows

    def save_session(self, pid, samples, quality_warning=None):
        self.profile(pid)
        vector = features(samples)
        with self.db() as db:
            sid = db.execute('INSERT INTO sessions(profile_id,created,samples,features,quality_warning) VALUES (?,?,?,?,?)',
                             (pid, time.time(), json.dumps(samples), json.dumps(vector), quality_warning)).lastrowid
        return sid

    def sessions(self):
        with self.db() as db:
            return [dict(r) for r in db.execute('SELECT * FROM sessions')]

    def identify(self, samples):
        query = features(samples)
        groups = {}
        for row in self.sessions():
            if row['quality_warning']:
                continue
            groups.setdefault(row['profile_id'], []).append(json.loads(row['features']))
        groups = {k: v for k, v in groups.items() if len(v) >= 3}
        if len(groups) < 2:
            return {'match': None, 'reason': 'Need at least two users with three separate sessions each'}
        distances = []
        for pid, rows in groups.items():
            center = [statistics.mean(col) for col in zip(*rows)]
            distance = math.sqrt(statistics.mean((a-b)**2 for a, b in zip(query, center)))
            distances.append((distance, pid))
        distances.sort()
        best, second = distances[:2]
        # Heuristic rejection, deliberately not presented as calibrated probability.
        accepted = best[0] < .06 and second[0] - best[0] > .015
        return {'match': best[1] if accepted else None, 'distance': round(best[0], 4),
                'reason': 'Experimental candidate; confirm manually' if accepted else 'Unknown or ambiguous pattern',
                'model': 'nearest centroid of raw ADC session statistics; not biometric authentication'}

    def suggestions(self, pid, samples):
        profile = self.profile(pid)
        if not profile['calibration'] or not all(profile['calibration']) or profile['limits'] is None:
            return {'status': 'needs_configuration', 'message': 'Measured angle calibration and clinician-approved maximum angles are required.'}
        features(samples)  # Minimum measurement duration.
        output = []
        for i, finger in enumerate(FINGERS):
            cal = profile['calibration'][i]
            values = [angle(s['raw'][i], cal) for s in samples]
            span = max(values) - min(values)
            target = min(profile['limits'][i], min(values) + .8 * span)
            within = all(min(cal[:2]) <= s['raw'][i] <= max(cal[:2]) for s in samples)
            output.append({'finger': finger, 'observed_min_deg': min(values), 'observed_max_deg': max(values),
                           'range_deg': round(span, 2), 'candidate_target_deg': round(target, 2) if span >= 5 and within and target > min(values) else None,
                           'practice': 'Slow individual finger flex and release; clinician review required',
                           'quality': 'within calibrated range' if within else 'outside calibration; recalibrate'})
        return {'status': 'review_required', 'fingers': output,
                'message': 'Rule-based practice candidates, not a treatment plan; no automatic increase of limits.'}
