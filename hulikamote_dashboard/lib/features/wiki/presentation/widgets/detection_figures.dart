import '../../domain/detection_pipeline_content.dart';
import '../../domain/detection_pipeline_rules.dart';
import 'detection_figure_kit.dart';
import 'detection_judge_painters.dart';
import 'detection_spine_painters.dart';

/// How tall each figure of the Detection Pipeline is, as width / height.
double figureAspect(DetectionFigure f) => switch (f) {
      DetectionFigure.holdConfirm || DetectionFigure.marginConfirm => 3.2,
      DetectionFigure.exitConfirm => 3.0,
      _ => 2.5,
    };

/// The animated picture of one step: [t] is the time in the loop (0 to 1), [dark] the look. Null for the vote step, which is a small
/// simulator the page draws itself. Shared by the Detection Pipeline page and the Violation Log.
FigurePainter? figurePainterFor(
  DetectionFigure figure,
  double t,
  bool dark, {
  double cutoff = kDefaultCutoff,
  String confirmCaption = '',
}) =>
    switch (figure) {
      DetectionFigure.frames => FramesPainter(t, dark),
      DetectionFigure.detector => DetectorPainter(t, dark, cutoff: cutoff),
      DetectionFigure.zoneFilter => ZoneFilterPainter(t, dark),
      DetectionFigure.tracker => TrackerPainter(t, dark),
      DetectionFigure.ledger => LedgerPainter(t, dark),
      DetectionFigure.stopped => StoppedPainter(t, dark),
      DetectionFigure.wrongWay => WrongWayPainter(t, dark),
      DetectionFigure.wrongTurn => WrongTurnPainter(t, dark),
      DetectionFigure.crossLine => CrossLinePainter(t, dark),
      DetectionFigure.vehicleType => VehicleTypePainter(t, dark),
      DetectionFigure.weaving => WeavingPainter(t, dark),
      DetectionFigure.signal => SignalPainter(t, dark),
      DetectionFigure.riders => RidersPainter(t, dark),
      DetectionFigure.onboard => OnboardPainter(t, dark),
      DetectionFigure.helmet => HelmetPainter(t, dark),
      DetectionFigure.seatbelt => CabinPainter(t, dark, phoneVariant: false),
      DetectionFigure.phone => CabinPainter(t, dark, phoneVariant: true),
      DetectionFigure.mirror => MirrorPainter(t, dark),
      DetectionFigure.plate => PlatePainter(t, dark),
      DetectionFigure.holdConfirm => HoldConfirmPainter(t, dark, caption: confirmCaption),
      DetectionFigure.marginConfirm => MarginConfirmPainter(t, dark, caption: confirmCaption),
      DetectionFigure.exitConfirm => ExitConfirmPainter(t, dark),
      DetectionFigure.evidence => EvidencePainter(t, dark),
      DetectionFigure.ticket => TicketPainter(t, dark),
      DetectionFigure.voteConfirm => null,
    };
