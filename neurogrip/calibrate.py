"""Guided terminal calibration; run while Flask is connected to the glove."""
import argparse
import json
import urllib.request
import urllib.error


def run_calibration(profile, server='http://127.0.0.1:5000'):
    def post(path, data=None):
        req = urllib.request.Request(server + '/api/' + path,
            data=json.dumps(data or {}).encode(), headers={'Content-Type': 'application/json'}, method='POST')
        try:
            with urllib.request.urlopen(req, timeout=3) as response:
                return json.load(response)
        except urllib.error.HTTPError as exc:
            raise ValueError(json.load(exc).get('error', str(exc))) from exc

    post(f'profiles/{profile}/calibration/start')
    try:
        for pose, prompt in [('baseline', 'Keep your hand straight, or in your comfortable starting pose.'),
                             ('curl', 'Curl your fingers comfortably; never force the movement.')]:
            print(prompt + ' Hold still for 2 seconds.')
            data = {}
            if pose == 'curl':
                entered = input('Measured bend angles from baseline (index,middle,ring,pinky), or Enter for percent curl only: ').strip()
                if entered:
                    data['angles_deg'] = [float(x.strip()) for x in entered.split(',')]
            while True:
                input('Press Enter when stable to capture: ')
                try:
                    print(post('calibration/' + pose, data))
                    break
                except ValueError as exc:
                    print('Capture rejected:', exc)
                    if input('Retry? [Y/n] ').strip().lower() == 'n':
                        raise KeyboardInterrupt
        print(post('calibration/finish'))
        print('Saved. Assistance remains stopped. Recalibrate whenever the glove shifts or is removed.')
    except (KeyboardInterrupt, ValueError):
        post('calibration/cancel')
        print('\nCalibration cancelled; previous saved calibration kept.')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--profile', type=int, required=True)
    parser.add_argument('--server', default='http://127.0.0.1:5000')
    args = parser.parse_args()
    run_calibration(args.profile, args.server)


if __name__ == '__main__':
    main()
